"""Session focus tooling: AI-prompt builders for the focus planner,
focused study briefs, the session focus quiz (weakness-targeted 20-question
quiz with no-repeat guarantees), and topic tutor prompts."""

import json
import re
import time
from datetime import date as dt_date
from typing import List, Optional

import anthropic
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
from routers.quiz.shared import (
    _allocate_quiz_questions,
    _build_style_context,
    _filter_text_to_topics,
    _focus_priority_rank,
    _is_repeat,
    _jaccard,
    _MASTERY_MIN_QUESTIONS,
    _normalise_questions,
    _q_fingerprint,
    _QUIZ_DEDUP_THRESHOLD,
    _quiz_format_prompt,
    _run_quiz_generation,
    _tier_is_target,
    _topic_tier,
    _topics_covered_by_text,
)

router = APIRouter()


class FocusedBriefIn(BaseModel):
    minor_topic_ids: List[int]



def _build_subject_prompt(subject_name, critical, quiz_weak, conf_weak, untested):
    """Build a NotebookLM prompt covering one subject's weak outcomes."""
    from datetime import date
    today = date.today().strftime("%Y-%m-%d")
    sep = "─" * 52

    seen_names = set()   # deduplicate outcomes that share a name across topics

    def fmt_section(outcomes, label):
        unique = []
        for o in outcomes:
            if o["name"] not in seen_names:
                seen_names.add(o["name"])
                unique.append(o)
        if not unique:
            return []
        out = [sep, label, sep, ""]
        for o in unique:
            acc  = f"{o['accuracy']}%" if o["accuracy"] is not None else "no quiz data"
            conf = (f"M:{o['conf_mech']}/5  S:{o['conf_struct']}/5"
                    if o["conf_mech"] is not None else "unrated")
            out.append(f"  {o['name']}")
            out.append(f"  Bloom: {o['bloom_level'].upper()}   Quiz: {acc}   Confidence: {conf}")
            weak_mts = sorted(
                [mt for mt in o["minor_topics"]
                 if (mt["accuracy"] is not None and mt["accuracy"] < 65)
                 or  mt["question_count"] == 0],
                key=lambda m: (m["accuracy"] or 200),
            )[:6]
            if weak_mts:
                out.append("  Weak subtopics:")
                for mt in weak_mts:
                    mt_acc = f"{mt['accuracy']}%" if mt["accuracy"] is not None else "untested"
                    out.append(f"    - {mt['name']}  [{mt_acc}]")
            out.append("")
        return out

    weak_all = critical + quiz_weak + conf_weak

    # Dominant Bloom level across this subject's weak outcomes
    bloom_counts = {}
    for o in weak_all:
        bloom_counts[o["bloom_level"]] = bloom_counts.get(o["bloom_level"], 0) + 1
    dominant = max(bloom_counts, key=bloom_counts.get) if bloom_counts else "recall"

    bloom_guidance = {
        "recall":      "Focus on definitions, mechanisms, and basic facts.\n"
                       "  Question styles: 'Name...', 'List...', 'Describe the steps of...', 'What is...'",
        "application": "Focus on applying knowledge to clinical or practical scenarios.\n"
                       "  Question styles: 'What would happen if...', 'A patient presents with... what is occurring?',\n"
                       "  'How does X affect Y?', 'Explain why...'",
        "integration": "Focus on cross-topic connections — how concepts from different systems interact, clinical consequences, and integrated reasoning.\n"
                       "  Question styles: 'Compare and contrast...', 'Explain the relationship between...',\n"
                       "  'Why does X lead to Y rather than Z?', 'Evaluate the significance of...'",
    }

    # Top weak minor topics (deduplicated by name)
    seen_mt, weak_mts = set(), []
    for o in weak_all:
        for mt in o["minor_topics"]:
            if mt["name"] not in seen_mt and (
                (mt["accuracy"] is not None and mt["accuracy"] < 65)
                or mt["question_count"] == 0
            ):
                weak_mts.append(mt["name"])
                seen_mt.add(mt["name"])

    lines = [
        f"{subject_name.upper()} — NOTEBOOKLM FOCUS PROMPT — {today}",
        "",
        "Use the source materials in this notebook to make a quiz based on the specific",
        "outcomes and subtopics listed below.",
        "",
    ]
    lines += fmt_section(critical,  "[!!] CRITICAL — low quiz accuracy AND low confidence")
    lines += fmt_section(quiz_weak, "[ !] QUIZ WEAK — quiz accuracy below 65%")
    lines += fmt_section(conf_weak, "[ ~] CONFIDENCE WEAK — self-rated below 3/5")

    if untested:
        untested_unique = []
        for o in untested:
            if o["name"] not in seen_names:
                seen_names.add(o["name"])
                untested_unique.append(o)
        if untested_unique:
            lines += [sep, "[  ] UNTESTED — no quiz data or ratings yet", sep, ""]
            for o in untested_unique[:8]:
                lines.append(f"  {o['name']}")
            lines.append("")

    lines += [
        sep,
        f"QUIZ REQUEST — {dominant.upper()} LEVEL",
        sep,
        "",
        f"Using only the outcomes and subtopics listed above, please make a quiz of 20 {dominant.upper()} questions.",
        "The quiz must be based specifically on the content identified in this prompt — not general questions about the subject.",
        "",
        bloom_guidance.get(dominant, ""),
        "",
        "Prioritise CRITICAL outcomes first, then QUIZ WEAK, then CONFIDENCE WEAK.",
    ]
    if weak_mts:
        lines += ["", "Pay particular attention to these subtopics:"]
        for name in weak_mts[:8]:
            lines.append(f"  - {name}")
    lines += [
        "",
        "After the quiz, give me a short paragraph summarising the key mechanisms",
        "I need to consolidate across these areas.",
    ]
    return "\n".join(lines)


def _build_overview_prompt(subjects_data):
    """Build a high-level cross-subject overview (not for pasting into a notebook)."""
    from datetime import date
    today = date.today().strftime("%Y-%m-%d")
    sep = "─" * 52

    total_c = sum(s["counts"]["critical"]  for s in subjects_data)
    total_q = sum(s["counts"]["quiz_weak"] for s in subjects_data)
    total_f = sum(s["counts"]["conf_weak"] for s in subjects_data)
    total_u = sum(s["counts"]["untested"]  for s in subjects_data)

    lines = [
        f"FOCUS OVERVIEW — {today}",
        "",
        f"  Critical (both signals):   {total_c} outcome(s)",
        f"  Quiz weak (<65%):          {total_q} outcome(s)",
        f"  Confidence weak (<3/5):    {total_f} outcome(s)",
        f"  Untested (no data):        {total_u} outcome(s)",
        "",
        sep,
        "BY SUBJECT",
        sep,
        "",
    ]
    for s in subjects_data:
        total_weak = s["counts"]["critical"] + s["counts"]["quiz_weak"] + s["counts"]["conf_weak"]
        if total_weak == 0 and s["counts"]["untested"] == 0:
            continue
        lines.append(f"  {s['subject']}")
        parts = []
        if s["counts"]["critical"]:  parts.append(f"{s['counts']['critical']} critical")
        if s["counts"]["quiz_weak"]: parts.append(f"{s['counts']['quiz_weak']} quiz weak")
        if s["counts"]["conf_weak"]: parts.append(f"{s['counts']['conf_weak']} confidence weak")
        if s["counts"]["untested"]:  parts.append(f"{s['counts']['untested']} untested")
        lines.append(f"  {', '.join(parts)}")
        lines.append("")

    lines += [
        sep,
        "Use the individual subject prompts below to paste into each NotebookLM notebook.",
        sep,
    ]
    return "\n".join(lines)


@router.get("/api/dashboard/focus-planner")
def get_focus_planner(unit_id: Optional[int] = None):
    outcomes  = db.get_focus_planner_data(unit_id)
    critical  = [o for o in outcomes if o["priority"] == "critical"]
    quiz_weak = [o for o in outcomes if o["priority"] == "quiz"]
    conf_weak = [o for o in outcomes if o["priority"] == "confidence"]
    untested  = [o for o in outcomes if o["priority"] == "untested"]

    # Group weak outcomes by subject
    all_subjects = sorted({o["subject_name"] for o in outcomes})
    subject_prompts = []
    for subj in all_subjects:
        s_crit = [o for o in critical  if o["subject_name"] == subj]
        s_quiz = [o for o in quiz_weak if o["subject_name"] == subj]
        s_conf = [o for o in conf_weak if o["subject_name"] == subj]
        s_unt  = [o for o in untested  if o["subject_name"] == subj]
        counts = {
            "critical":  len(s_crit),
            "quiz_weak": len(s_quiz),
            "conf_weak": len(s_conf),
            "untested":  len(s_unt),
        }
        # Only include subjects that have at least one flagged outcome
        if any(counts.values()):
            subject_prompts.append({
                "subject": subj,
                "counts":  counts,
                "prompt":  _build_subject_prompt(subj, s_crit, s_quiz, s_conf, s_unt),
            })

    overview = _build_overview_prompt(subject_prompts)
    overdue_count = len(db.get_due_for_review(unit_id=unit_id))

    return {
        "critical":  critical,
        "quiz_weak": quiz_weak,
        "conf_weak": conf_weak,
        "untested":  untested,
        "counts": {
            "critical":  len(critical),
            "quiz_weak": len(quiz_weak),
            "overdue":   overdue_count,
            "untested":  len(untested),
        },
        "overview_prompt":  overview,
        "subject_prompts":  subject_prompts,
    }


# ── Focused Brief ────────────────────────────────────────────────────────────────

def _build_focused_brief_prompt(topics):
    from datetime import date
    today = date.today().strftime("%Y-%m-%d")

    lines = [
        "--- FOCUSED STUDY BRIEF ---",
        f"Date: {today}",
        "",
        f"SESSION FOCUS — {len(topics)} MINOR TOPIC{'S' if len(topics) != 1 else ''}",
        "Today's session covers these areas. Spend ~10 minutes on each.",
        "",
    ]

    for i, t in enumerate(topics, 1):
        acc_str = f"{t['accuracy']}%" if t["accuracy"] is not None else "no quiz data"
        q_detail = (
            f" ({t['correct_count']}/{t['question_count']} correct)"
            if t["question_count"] else ""
        )
        lines += [
            f"{i}. {t['name']}",
            f"   Parent outcome: {t['outcome_name']}  ({t['bloom_level'].upper()})",
            f"   {t['subject_name']} › {t['topic_name']}",
            f"   Quiz: {acc_str}{q_detail}",
            "",
        ]

    lines += [
        "TUTOR INSTRUCTIONS",
        "- Skip the Process Map (Phase 1) unless the student says they have not encountered this topic.",
        "- Open with: \"What do you already know about [topic]?\" — never explain first.",
        "- Run the Feynman Check (Phase 4) for each topic: Elenchus → Maieutics → return to fundamentals.",
        "- Target ~10 minutes per topic. If running long, anchor what is known and move on.",
        "- End with the Closing Reflection (Phase 5) across all topics.",
    ]

    return "\n".join(lines)


@router.post("/api/session/brief")
def generate_focused_brief(body: FocusedBriefIn):
    topics = db.get_focused_brief_data(body.minor_topic_ids)
    if not topics:
        raise HTTPException(status_code=400, detail="No valid minor topics found.")
    return {"prompt": _build_focused_brief_prompt(topics), "topics": topics}


class FocusQuizIn(BaseModel):
    unit_id:         int
    minor_topic_ids: List[int]
    n_questions:     int = 20
    question_format: str = "mcq"

@router.post("/api/session/focus-quiz")
def generate_focus_quiz(body: FocusQuizIn):
    """Generate a quiz from the session focus minor topics. The system
    auto-resolves which notebook source PDFs cover those topics — no manual
    notebook selection needed.

    Strictly unit-scoped: source PDFs are only matched against notebooks
    belonging to body.unit_id.
    """
    if not body.minor_topic_ids:
        raise HTTPException(status_code=400, detail="Select at least one focus topic first.")

    print(f"[focus-quiz] received minor_topic_ids={body.minor_topic_ids} unit_id={body.unit_id}")

    sources, primary_notebook_id, unmatched = db.resolve_sources_for_minor_topics(
        body.minor_topic_ids, body.unit_id
    )
    if not sources or primary_notebook_id is None:
        # Look up topic names for a clearer error message
        conn = db.get_conn()
        ph = ",".join("?" * len(body.minor_topic_ids))
        names = [r["name"] for r in conn.execute(
            f"SELECT name FROM minor_topics WHERE id IN ({ph})", body.minor_topic_ids
        ).fetchall()]
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=(
                "Could not find the lecture PDFs for these focus topics in this unit's "
                "notebooks. Make sure the source PDFs are uploaded to a notebook in this "
                f"unit. Topics with no matching PDF: {', '.join(names) or 'unknown'}."
            )
        )

    # PDF text is filtered per-source after topic names are resolved (see below)

    # Topic names, source_pdf, and bloom history per topic
    conn = db.get_conn()
    ph = ",".join("?" * len(body.minor_topic_ids))
    topic_rows = conn.execute(
        f"""SELECT mt.id, mt.name, mt.source_pdf, lo.name AS outcome_name
            FROM   minor_topics mt
            LEFT JOIN learning_outcomes lo ON mt.outcome_id = lo.id
            WHERE  mt.id IN ({ph})""",
        body.minor_topic_ids,
    ).fetchall()
    conn.close()
    topic_map      = {r["id"]: r["name"]         for r in topic_rows}
    outcome_map    = {r["id"]: r["outcome_name"] for r in topic_rows}
    source_pdf_map = {r["id"]: (r["source_pdf"] or "") for r in topic_rows}
    print(f"[focus-quiz] topic_map={topic_map}")

    print(f"[focus-quiz] source_pdf_map={source_pdf_map}")

    bloom_history = db.get_bloom_accuracy_per_minor_topic(body.minor_topic_ids)

    # ── Previously answered questions — wrong ones re-included directly ────────
    prev_answered = db.get_previously_answered_questions(body.minor_topic_ids)

    # Collect wrong questions (to include directly as re-tests)
    wrong_questions: list = []
    seen_wrong_texts: set = set()
    for tid in body.minor_topic_ids:
        for wq in prev_answered.get(tid, {}).get("wrong", []):
            k = wq["text"].strip().lower()
            if k not in seen_wrong_texts:
                seen_wrong_texts.add(k)
                wrong_questions.append(wq)

    # Collect correct question texts (to tell AI to avoid repeating)
    correct_texts: list = []
    seen_correct: set = set()
    for tid in body.minor_topic_ids:
        for t in prev_answered.get(tid, {}).get("correct_texts", []):
            k = t.strip().lower()
            if k not in seen_correct:
                seen_correct.add(k)
                correct_texts.append(t)

    TARGET = 20  # always exactly 20 questions

    # Include previously-wrong questions for retesting, capped at half the quiz
    direct_wrong = wrong_questions[:TARGET // 2]
    # AI must generate enough new questions to fill the rest
    n_new = TARGET - len(direct_wrong)
    n_request = n_new + 4

    # Separate topics: untested (never quizzed) vs tested-but-weak
    untested_ids = [tid for tid in body.minor_topic_ids if not bloom_history.get(tid)]
    weak_ids     = [tid for tid in body.minor_topic_ids if bloom_history.get(tid)]

    # ── Per-topic bloom priority and question allocation for AI questions ──────
    def _weak_bloom(tid):
        h = bloom_history.get(tid, {})
        rec_acc = h.get("recall",      {}).get("accuracy")
        app_acc = h.get("application", {}).get("accuracy")
        if rec_acc is None and app_acc is None:
            return "recall"
        if rec_acc is None:
            return "recall"
        if app_acc is None:
            return "application"
        return "recall" if rec_acc <= app_acc else "application"

    n_topics = len(body.minor_topic_ids)
    base_per_topic = n_request // n_topics if n_topics else 0
    remainder      = n_request % n_topics  if n_topics else 0

    def _combined_accuracy(tid):
        h = bloom_history.get(tid, {})
        accs = [v["accuracy"] for v in h.values() if v.get("accuracy") is not None]
        return sum(accs) / len(accs) if accs else -1  # -1 = untested → highest priority

    sorted_ids = sorted(body.minor_topic_ids, key=_combined_accuracy)
    topic_alloc = {}
    for i, tid in enumerate(sorted_ids):
        topic_alloc[tid] = base_per_topic + (1 if i < remainder else 0)

    # Build the per-topic allocation block for the prompt
    alloc_lines = []
    for tid in body.minor_topic_ids:
        name    = topic_map.get(tid, str(tid))
        outcome = outcome_map.get(tid, "")
        bloom   = _weak_bloom(tid)
        count   = topic_alloc[tid]
        h       = bloom_history.get(tid, {})
        rec_acc = h.get("recall",      {}).get("accuracy")
        app_acc = h.get("application", {}).get("accuracy")
        rec_str = f"{rec_acc:.0f}%" if rec_acc is not None else "untested"
        app_str = f"{app_acc:.0f}%" if app_acc is not None else "untested"
        if tid in untested_ids:
            tag = "UNTESTED — generate completely new questions never asked before"
        else:
            tag = f"recall acc: {rec_str}, application acc: {app_str}"
        outcome_str = f" | learning outcome: {outcome}" if outcome and outcome.lower() != name.lower() else ""
        alloc_lines.append(
            f'- "{name}"{outcome_str}: {count} {bloom.upper()} question{"s" if count != 1 else ""} ({tag})'
        )

    priority_block = (
        "\n\nPRIORITY ORDER:"
        "\n1. UNTESTED topics first — generate brand-new questions for topics marked UNTESTED above"
        "\n2. WEAK topics next — generate questions on concepts with low accuracy"
        "\n3. NEVER repeat questions the student already answered correctly"
    )

    per_topic_block = (
        "\n\nPER-TOPIC EMPHASIS — use these counts as a guide for how to spread questions "
        "across topics (prioritise UNTESTED and low-accuracy topics):\n"
        + "\n".join(alloc_lines)
        + "\nEach question's bloom_level SHOULD match the level shown for its topic."
        "\nbloom_level must be ONLY 'recall' or 'application' — NEVER 'integration'."
    )

    # Past paper style — strictly this unit's papers
    past_examples = db.get_past_paper_examples(unit_id=body.unit_id)
    style_context = _build_style_context(past_examples, n=5)

    # Build topic-scope block — names + outcomes first so the model's primary frame is the session topics
    session_topic_names = list(topic_map.values())
    if not session_topic_names:
        raise HTTPException(
            status_code=400,
            detail=(
                "None of the selected minor topic IDs were found in the database. "
                "Re-link topics in your tracker and try again."
            )
        )

    # Pre-filter per PDF — only keep sections for topics that came FROM this specific PDF.
    # This prevents cross-PDF contamination when two PDFs both have a "Kidneys" section:
    # each PDF only contributes content for its own topics.
    #
    # Build: source_id → list of topic names whose source_pdf fuzzy-matches this notebook file.
    # Reuse the same keyword matching logic used in resolve_sources_for_minor_topics.
    from database.quiz_stats import _filename_keywords as _fkw, _tokens_match as _tmatch

    def _pdf_topics_for_source(notebook_filename: str) -> list:
        """Return topic names for this session whose source_pdf fuzzy-matches notebook_filename."""
        nf_kw = _fkw(notebook_filename)
        result = []
        for tid in body.minor_topic_ids:
            sp = source_pdf_map.get(tid, "")
            if not sp:
                continue
            sp_kw = _fkw(sp)
            if not sp_kw:
                continue
            # Exact match first
            if sp == notebook_filename:
                name = topic_map.get(tid)
                if name:
                    result.append(name)
                continue
            # Fuzzy: fraction of source_pdf keywords that match notebook keywords
            matched = sum(1 for w in sp_kw if any(_tmatch(w, c) for c in nf_kw))
            score = matched / len(sp_kw) if sp_kw else 0
            if score >= 0.40:
                name = topic_map.get(tid)
                if name:
                    result.append(name)
        return result

    filtered_parts: list[str] = []
    total_raw = 0
    for s in sources:
        pdf_name = s.get("filename") or s.get("title") or "PDF"
        raw_text = s.get("extracted_text") or ""
        raw_len  = len(raw_text)
        total_raw += raw_len

        per_pdf_topic_names = _pdf_topics_for_source(pdf_name)

        # Fallback: if no per-PDF topics resolved, use all session topics
        if not per_pdf_topic_names:
            per_pdf_topic_names = session_topic_names
            print(f"[focus-quiz]   WARNING: no per-PDF topics resolved for {pdf_name!r}, using all session topics")

        print(f"[focus-quiz]   per-PDF topics for {pdf_name!r}: {per_pdf_topic_names}")
        try:
            filtered = _filter_text_to_topics(raw_text, per_pdf_topic_names, pdf_name=pdf_name)
        except Exception as exc:
            print(f"[focus-quiz] WARNING: filtering raised {type(exc).__name__}: {exc} — skipping PDF")
            filtered = ""
        filt_len  = len(filtered)
        retention = (filt_len / raw_len * 100) if raw_len else 0.0
        print(f"[focus-quiz] PDF: {pdf_name!r}")
        print(f"[focus-quiz]   raw:      {raw_len} chars")
        print(f"[focus-quiz]   filtered: {filt_len} chars")
        print(f"[focus-quiz]   retained: {retention:.1f}%")
        print(f"[focus-quiz]   preview:  {filtered[:300]!r}")
        if filtered:
            # Pass 1 matched — already session-topic-specific; store separately so
            # the non-session scrubber doesn't strip sub-item content that IS the topic.
            filtered_parts.append(("pass1", f"[Source: {pdf_name}]\n{filtered}"))
        else:
            # Filter found no matching sections — fall back to raw text for this
            # PDF, capped at 8000 chars so the prompt doesn't overflow.
            print(f"[focus-quiz] FALLBACK: no matching sections in {pdf_name!r}, using raw text (capped)")
            if raw_text:
                filtered_parts.append(("fallback", f"[Source: {pdf_name}]\n{raw_text[:8000]}"))

    combined_text = "\n\n---\n\n".join(text for _, text in filtered_parts)
    if len(combined_text) < 500:
        print(
            f"[focus-quiz] NOTE: filtered text only {len(combined_text)} chars "
            f"(total raw {total_raw} chars). "
            f"Topics: {session_topic_names}"
        )
    print(f"[focus-quiz] combined text: {len(combined_text)} chars (total raw: {total_raw} chars)")

    # ── Scrub sentences about non-session minor topics (fallback content only) ──
    # Pass 1–filtered content is already session-topic-specific; scrubbing it would
    # strip sub-item descriptions that ARE the topic (e.g. "Fundus of Uterus" inside
    # a "Parts of the Uterus" section). Only scrub raw-text fallback content where
    # non-session material may leak in.
    fallback_texts = [text for kind, text in filtered_parts if kind == "fallback"]
    if fallback_texts:
        conn = db.get_conn()
        all_mt_rows = conn.execute("""
            SELECT mt.name FROM minor_topics mt
            JOIN learning_outcomes lo ON mt.outcome_id = lo.id
            JOIN topics t ON lo.topic_id = t.id
            JOIN subjects s ON t.subject_id = s.id
            WHERE s.unit_id = ?
        """, [body.unit_id]).fetchall()
        conn.close()

        session_name_set = set(session_topic_names)
        non_session_names = [r["name"] for r in all_mt_rows if r["name"] not in session_name_set]

        def _norm_s(s: str) -> str:
            return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()

        norm_non_session = [_norm_s(n) for n in non_session_names if n]

        def _sentence_is_about_non_session(sentence: str) -> bool:
            s = _norm_s(sentence)
            s = re.sub(r"^(the|a|an|each|these|those|this|that|its|their)\s+", "", s)
            for nn in norm_non_session:
                if s.startswith(nn):
                    return True
            return False

        scrubbed_fallback = []
        for text in fallback_texts:
            scrubbed_parts = []
            for para in text.split("\n\n"):
                sentences = re.split(r"(?<=[.!?])\s+", para)
                kept = [sent for sent in sentences if not _sentence_is_about_non_session(sent)]
                rejoined = " ".join(kept).strip()
                if rejoined:
                    scrubbed_parts.append(rejoined)
            scrubbed_fallback.append("\n\n".join(scrubbed_parts))

        # Rebuild combined_text: pass1 parts untouched, fallback parts scrubbed
        ordered_parts = []
        fb_idx = 0
        for kind, text in filtered_parts:
            if kind == "pass1":
                ordered_parts.append(text)
            else:
                ordered_parts.append(scrubbed_fallback[fb_idx])
                fb_idx += 1
        combined_text = "\n\n---\n\n".join(ordered_parts)

    print(f"[focus-quiz] after non-session scrub: {len(combined_text)} chars")

    topic_scope_lines = []
    for tid in body.minor_topic_ids:
        name    = topic_map.get(tid, str(tid))
        outcome = outcome_map.get(tid, "") or ""
        if outcome and outcome.lower() != name.lower():
            topic_scope_lines.append(f"- {name} — {outcome}")
        else:
            topic_scope_lines.append(f"- {name}")
    topic_scope_block = "\n".join(topic_scope_lines)

    mt_context = (
        "\n\nFor the minor_topic field, use ONLY one of these exact topic names:\n"
        + "\n".join(f"- {name}" for name in session_topic_names)
    )

    topic_names_bullet = "\n".join(f"   • {name}" for name in session_topic_names)
    system_prompt = (
        "You are a quiz generator. You will be given ONLY the exact sections of a study "
        "document that belong to today's session topics. This content is the COMPLETE and "
        "ONLY source you may use — you have no access to any other material.\n\n"
        "STRICT RULES:\n"
        "1. Generate questions ONLY from facts explicitly stated in the provided sections.\n"
        "2. Do NOT use your general knowledge. If something is not written in the provided "
        "text, do not test it — even if you know it is true.\n"
        "3. Do NOT generate questions about terms that appear only in passing as a reference "
        "(e.g. if the Kidneys section mentions 'ureters' once as a destination, do not write "
        "a question about ureters — the ureters are not being taught in this section).\n"
        "4. Every question must be directly and fully answerable from the provided text alone.\n"
        "5. Treat the section headings as hard boundaries: content under heading X may only "
        "be used for questions about topic X.\n"
        f"6. The ONLY permitted topics for this quiz are:\n{topic_names_bullet}\n"
        "   Do NOT write questions about any topic not in this list, even if you see "
        "related content in the text. Each question's minor_topic field MUST be one of "
        "the names above, spelled exactly as shown."
    )

    if not combined_text.strip():
        raise HTTPException(
            status_code=400,
            detail=(
                "No lecture content was found for these topics after filtering. "
                "Make sure the source PDFs are uploaded to a notebook in this unit "
                "and that the topic names match the PDF content."
            ),
        )

    # ── Dedup + topic-snap helpers ────────────────────────────────────────────
    # Fingerprint / Jaccard / threshold are module-level (shared with the notebook
    # quiz path so both engines prevent repeats identically). See _q_fingerprint.
    DEDUP_THRESHOLD = _QUIZ_DEDUP_THRESHOLD

    # Snap a model-provided minor_topic onto a canonical session topic name.
    # NEVER drops a question — unmatched ones are spread round-robin to maximise coverage.
    def _norm_topic(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", (s or "").lower()).strip()

    _canon_by_norm = {_norm_topic(n): n for n in session_topic_names}
    _spread_cycle  = list(session_topic_names)
    _spread_idx    = [0]

    def _snap_topic(raw_name: str) -> str:
        nt = _norm_topic(raw_name)
        if nt in _canon_by_norm:
            return _canon_by_norm[nt]
        for norm_name, canon in _canon_by_norm.items():        # fuzzy: containment either way
            if nt and (nt in norm_name or norm_name in nt):
                return canon
        canon = _spread_cycle[_spread_idx[0] % len(_spread_cycle)]
        _spread_idx[0] += 1
        return canon

    # ── Prompt builder (rebuilt each round with a growing avoid-list) ──────────
    def _build_prompt(n_want: int, avoid_texts: list) -> str:
        fmt = _quiz_format_prompt(body.question_format, n_want)
        avoid = ""
        if avoid_texts:
            avoid = (
                "\n\nQUESTIONS TO AVOID — do NOT generate these or anything similar "
                "(already asked this run, or already answered correctly in the past):\n"
                + "\n".join(f"- {t}" for t in avoid_texts[:80])
            )
        return (
            f"The following are the ONLY sections you may use to write quiz questions. "
            f"Do NOT generate questions about anything outside these sections, even if you "
            f"recognise the subject matter from general knowledge.\n\n"
            f"SESSION TOPICS (spread questions across ALL of these):\n{topic_scope_block}\n\n"
            f"{fmt}"
            f"{per_topic_block}{priority_block}{avoid}"
            f"{style_context}"
            f"\nIMPORTANT: Generate as many questions as the content supports (up to {n_want} total). COVERAGE RULE — cover as "
            f"MANY different topics as possible: write at least ONE question for EVERY topic listed "
            f"above (that has supporting content) BEFORE writing a second question for any topic. "
            f"Only add extra questions to a topic once every other topic has one. Every question "
            f"must be about one of the listed topics."
            f"{mt_context}\n\n"
            f"=== SESSION CONTENT (this is ALL the content available to you) ===\n"
            f"{combined_text[:14000]}\n"
            f"=== END OF SESSION CONTENT ===\n\n"
            f"Return ONLY the JSON array, no other text."
        )

    print("=" * 80)
    print("[focus-quiz] SYSTEM PROMPT (full):")
    print(system_prompt)
    print(f"[focus-quiz] topics={session_topic_names}")
    print(f"[focus-quiz] combined_text length={len(combined_text)} chars")
    print(f"[focus-quiz] TARGET={TARGET} | retests={len(direct_wrong)} | n_new={n_new}")
    print("=" * 80)

    # ── Closed-loop generation: collect a per-topic pool, then pick a balanced set ──
    # Bucketing by topic + round-robin selection guarantees the NEW questions are
    # spread evenly across every session topic — instead of one topic dominating
    # (and being the only one that visibly changes on regenerate).
    seen_fps: list = [_q_fingerprint(t) for t in correct_texts]  # never repeat past-correct
    pool_by_topic: dict = {name: [] for name in session_topic_names}
    generated_texts: list = []
    MAX_ATTEMPTS = 2

    def _pool_total() -> int:
        return sum(len(v) for v in pool_by_topic.values())

    for attempt in range(MAX_ATTEMPTS):
        have = _pool_total()
        if have >= n_new:
            break
        need = n_new - have
        want = need + 4
        prompt = _build_prompt(want, correct_texts + generated_texts)
        try:
            raw_qs = _run_quiz_generation(
                prompt, max_tokens=min(8000, want * 300 + 500), system=system_prompt, n_questions=want
            )
        except anthropic.RateLimitError:
            if _pool_total():
                break                                # use what we have rather than 429 the whole quiz
            raise HTTPException(status_code=429, detail="Rate limit hit — try again in ~60s.")
        except HTTPException:
            # Controlled generation error from _run_quiz_generation — almost always the
            # model returning prose instead of JSON because the filtered content is too
            # thin for these topics. Don't abort the whole quiz: stop generating and fall
            # through to assembly so retests / any pooled questions can still fill it.
            # If we end up with nothing, the empty-quiz guard below raises a clear error.
            print("[focus-quiz] generation HTTPException — stopping generation, using what we have")
            break
        except Exception as exc:
            import traceback as _tb
            _tb.print_exc()
            if _pool_total():
                break
            raise HTTPException(status_code=500,
                detail=f"Quiz generation failed: {type(exc).__name__}: {exc}")

        batch = _normalise_questions(raw_qs)
        added = 0
        for q in batch:
            text = (q.get("text") or "").strip()
            if not text:
                continue
            if q.get("bloom_level") == "integration":
                q["bloom_level"] = "recall"
            fp = _q_fingerprint(text)
            if any(_jaccard(fp, s) >= DEDUP_THRESHOLD for s in seen_fps):
                continue
            topic = _snap_topic(q.get("minor_topic"))
            q["minor_topic"] = topic
            seen_fps.append(fp)
            generated_texts.append(text)
            pool_by_topic.setdefault(topic, []).append(q)
            added += 1
        print(f"[focus-quiz] attempt {attempt+1}: asked {want}, model gave {len(batch)}, "
              f"kept {added} (pool {_pool_total()}, topics covered "
              f"{sum(1 for v in pool_by_topic.values() if v)}/{n_topics})")
        if added == 0:
            break                                    # model has nothing fresh left — stop spending calls

    # ── Balanced round-robin pick: weakest/untested topics first ──────────────
    # One question per topic per pass, cycling until we have n_new. A content-rich
    # topic can only pull ahead once every other topic is exhausted, so every
    # session topic gets a fair share and fresh questions on each regenerate.
    ordered_topics: list = []
    for tid in sorted_ids:                            # sorted_ids = weakest/untested first
        name = topic_map.get(tid)
        if name and name not in ordered_topics:
            ordered_topics.append(name)
    for name in pool_by_topic:                         # include any snapped-only names
        if name not in ordered_topics:
            ordered_topics.append(name)

    # Drain the WHOLE pool into one balanced ordering (one per topic per pass).
    # The first n_new are the primary "new" questions; anything beyond that is held
    # as spare_pool and used to backfill toward TARGET if retests get deduped away.
    ordered_new: list = []
    cursor = {name: 0 for name in pool_by_topic}
    progress = True
    while progress:
        progress = False
        for name in ordered_topics:
            bucket = pool_by_topic.get(name, [])
            if cursor[name] < len(bucket):
                ordered_new.append(bucket[cursor[name]])
                cursor[name] += 1
                progress = True

    new_questions: list = ordered_new[:n_new]
    spare_pool:    list = ordered_new[n_new:]

    dist: dict = {}
    for q in new_questions:
        dist[q.get("minor_topic")] = dist.get(q.get("minor_topic"), 0) + 1
    print(f"[focus-quiz] new-question distribution across topics: {dist}")

    def _norm_wrong(wq):
        return {
            "text":           wq["text"],
            "option_a":       wq.get("option_a", ""),
            "option_b":       wq.get("option_b", ""),
            "option_c":       wq.get("option_c", ""),
            "option_d":       wq.get("option_d", ""),
            "correct_answer": wq["correct_answer"],
            "explanation":    wq.get("explanation", ""),
            "bloom_level":    wq.get("bloom_level", "recall"),
            "minor_topic":    wq.get("minor_topic", ""),
        }

    # New questions first (fresh coverage), then wrong-answer retests (weakness targeting).
    # Retests are deduped against the freshly-generated questions (seen_fps already holds
    # every kept new-question fingerprint) so a regenerated "new" question can never
    # collide with a replayed retest — this is what was producing duplicates in one quiz.
    questions = list(new_questions)
    for wq in direct_wrong:
        if len(questions) >= TARGET:
            break
        fp = _q_fingerprint(wq.get("text", ""))
        if any(_jaccard(fp, s) >= DEDUP_THRESHOLD for s in seen_fps):
            continue
        seen_fps.append(fp)
        questions.append(_norm_wrong(wq))

    # Still short of 20? Backfill with MORE wrong-answer retests beyond the half-quiz cap —
    # this directly serves "keep feeding me what I got wrong" when new content runs thin.
    if len(questions) < TARGET and len(wrong_questions) > len(direct_wrong):
        for wq in wrong_questions[len(direct_wrong):]:
            if len(questions) >= TARGET:
                break
            fp = _q_fingerprint(wq.get("text", ""))
            if any(_jaccard(fp, s) >= DEDUP_THRESHOLD for s in seen_fps):
                continue
            seen_fps.append(fp)
            questions.append(_norm_wrong(wq))

    # Final backfill toward TARGET — if retests were deduped away (their texts collide
    # with the freshly generated questions), use the spare pooled questions we already
    # generated this run instead of discarding them. This is what gets us to 20 when the
    # content is genuinely thin and the model over-produced beyond n_new.
    #
    # spare_pool questions were already deduped against each other and against
    # new_questions during collection (their fingerprints live in seen_fps), so we do
    # NOT re-check them against seen_fps — that would self-match every one. We only need
    # to skip a spare that collides with a retest we just appended.
    n_extra_new = 0
    if len(questions) < TARGET and spare_pool:
        retest_fps = [_q_fingerprint(q.get("text", "")) for q in questions[len(new_questions):]]
        for q in spare_pool:
            if len(questions) >= TARGET:
                break
            fp = _q_fingerprint((q.get("text") or "").strip())
            if any(_jaccard(fp, s) >= DEDUP_THRESHOLD for s in retest_fps):
                continue
            questions.append(q)
            n_extra_new += 1

    questions = questions[:TARGET]
    n_new_used = len(new_questions) + n_extra_new
    n_retest = len(questions) - n_new_used
    print(f"[focus-quiz] final quiz: {len(questions)}/{TARGET} questions "
          f"({n_new_used} new + {n_retest} retest)")
    if len(questions) < TARGET:
        print(f"[focus-quiz] WARNING: only {len(questions)} questions — content too thin "
              f"to reach {TARGET} unique questions for these topics")

    # Nothing could be generated and there are no retests to fall back on.
    # Tag all failing topics as no_content so they're excluded from future focus selections.
    if not questions:
        for tid in body.minor_topic_ids:
            try:
                db.set_minor_topic_no_content(tid, True)
            except Exception:
                pass
        thin = ", ".join(session_topic_names) or "the selected topics"
        raise HTTPException(
            status_code=422,
            detail=(
                f"Couldn't generate a quiz — the lecture content matched for {thin} is too "
                f"sparse (the AI had almost nothing to work from). These topics have been "
                f"tagged as 'No Content' and will be excluded from future auto-selections. "
                f"Check that each topic's source PDF is uploaded to a notebook in this unit "
                f"and that the topic names match the PDF headings, then clear the tag to try again."
            ),
        )

    # Attach the unambiguous minor_topic_id to every question NOW — exactly like the
    # notebook quiz does via _attach_topic_ids — so saving to performance never relies
    # on fragile submit-time name resolution (which could mislink to the wrong topic).
    # Every question's minor_topic is a canonical session-topic name (new questions are
    # snapped via _snap_topic; retests carry their stored topic name), so we map it back
    # to the exact session minor_topic_id.
    _tid_by_norm_name = {_norm_topic(name): tid for tid, name in topic_map.items()}
    for q in questions:
        q["minor_topic_id"] = _tid_by_norm_name.get(_norm_topic(q.get("minor_topic")))

    return {
        "questions":           questions,
        "notebook_id":         primary_notebook_id,
        "minor_topic_ids":     body.minor_topic_ids,
        "unit_id":             body.unit_id,
        "sources_used":        [{"id": s["id"], "filename": s["filename"]} for s in sources],
        "unmatched_topic_ids": unmatched,
    }


class TopicPromptIn(BaseModel):
    minor_topic_id: int

@router.post("/api/session/topic-prompt")
def topic_quiz_prompt(body: TopicPromptIn):
    topics = db.get_focused_brief_data([body.minor_topic_id])
    if not topics:
        raise HTTPException(status_code=404, detail="Topic not found.")
    t = topics[0]
    from datetime import date
    today = date.today().strftime("%Y-%m-%d")
    sep = "─" * 52
    acc_str = f"{t['accuracy']}%" if t["accuracy"] is not None else "no quiz data"
    bloom = (t.get("bloom_level") or "recall").lower()
    bloom_guidance = {
        "recall":      "Focus on definitions, mechanisms, and basic facts.\n"
                       "  Question styles: 'Name...', 'List...', 'Describe the steps of...', 'What is...'",
        "application": "Focus on applying knowledge to clinical or practical scenarios.\n"
                       "  Question styles: 'What would happen if...', 'A patient presents with...',\n"
                       "  'How does X affect Y?', 'Explain why...'",
        "integration": "Focus on cross-topic connections — how concepts from different systems interact, clinical consequences, and integrated reasoning.\n"
                       "  Question styles: 'Compare and contrast...', 'Explain the relationship between...',\n"
                       "  'Why does X lead to Y rather than Z?', 'Evaluate the significance of...'",
    }
    conf_str = (
        f"M:{t['before_mech']}/5  S:{t['before_struct']}/5"
        if t.get("before_mech") is not None else "unrated"
    )
    lines = [
        f"{t['subject_name'].upper()} — NOTEBOOKLM FOCUS PROMPT — {today}",
        "",
        "Use the source materials in this notebook to make a quiz based on the specific",
        "outcome and subtopic listed below.",
        "",
        sep,
        f"OUTCOME: {t['outcome_name']}",
        f"BLOOM LEVEL: {bloom.upper()}",
        f"MINOR TOPIC: {t['name']}",
        f"Quiz accuracy: {acc_str}   Confidence: {conf_str}",
        sep,
        "",
        sep,
        f"QUIZ REQUEST — {bloom.upper()} LEVEL",
        sep,
        "",
        f"Using only the outcome and subtopic listed above, please make a quiz of 20 {bloom.upper()} questions.",
        "The quiz must be based specifically on the content identified in this prompt — not general questions about the subject.",
        "",
        bloom_guidance.get(bloom, ""),
        "",
        "After the quiz, give me a short paragraph summarising the key mechanisms I need to consolidate.",
    ]
    return {"prompt": "\n".join(lines)}


