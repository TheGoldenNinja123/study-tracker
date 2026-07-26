"""Notebook quiz generation and submission: weakness-targeted question
allocation across a notebook's sources, dedup against past-correct answers,
and result persistence that updates micro-topic accuracy."""

import json
import re
from datetime import date
from typing import List, Optional

import anthropic
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
from routers.quiz.shared import (
    QuizAnswerIn,
    _allocate_quiz_questions,
    _bloom_type_instruction,
    _build_style_context,
    _filter_text_to_topics,
    _is_repeat,
    _normalise_questions,
    _q_fingerprint,
    _quiz_format_prompt,
    _run_quiz_generation,
    _tier_is_target,
    _topic_tier,
    _topics_covered_by_text,
)

router = APIRouter()


class GenerateQuizIn(BaseModel):
    n_questions: int = 20
    mode: str = "mixed"               # legacy single-mode (kept for back-compat)
    modes: list[str] = []             # multi-select focus: e.g. ["weakest","untested"]
    source_ids: list[int] = []
    source_notebook_ids: list[int] = []
    focus_topics: list[str] = []
    bloom_type: str = "mixed"        # "recall" | "application" | "mixed" | "split"
    question_format: str = "mcq"
    recall_count: int = 0            # used when bloom_type = "split"
    application_count: int = 0       # used when bloom_type = "split"

class SubmitQuizIn(BaseModel):
    notebook_id: int
    session_name: str
    questions_with_answers: List[QuizAnswerIn]
    unit_id: Optional[int] = None  # used to scope minor-topic name lookup



@router.post("/api/notebooks/{notebook_id}/generate-quiz")
def generate_notebook_quiz(notebook_id: int, body: GenerateQuizIn):
    # Every notebook quiz is exactly 20 questions — no more, no less. Enforced
    # server-side so it holds regardless of what the client sends.
    body.n_questions = 20
    if body.recall_count or body.application_count:
        # Split mode (not in the current UI): keep the two counts summing to 20.
        body.recall_count = min(max(body.recall_count, 0), 20)
        body.application_count = 20 - body.recall_count

    sources = db.get_notebook_source_texts(notebook_id)
    if body.source_ids:
        sources = [s for s in sources if s["id"] in body.source_ids]
    if not sources:
        raise HTTPException(status_code=400, detail="No extracted text available for the selected PDFs.")

    # Notebook → unit → only seed style examples from THIS unit's past papers
    notebook_unit_id = db.get_notebook_unit_id(notebook_id)

    combined_text = "\n\n---\n\n".join(
        f"[Source: {s['title'] or s['filename'] or 'PDF'}]\n{s['extracted_text']}"
        for s in sources
    )

    # Gather all minor topics for tagging
    all_minor_topics = db.get_all_minor_topics()
    mt_by_name = {mt["name"].lower(): mt for mt in all_minor_topics}

    # ── Fetch previously answered questions (wrong = re-test, correct = avoid) ─
    # Identify minor topic IDs relevant to focus_topics or the full notebook scope
    focus_mt_ids = []
    if body.focus_topics:
        focus_mt_ids = [
            mt["id"] for mt in all_minor_topics
            if any(ft.lower() in mt["name"].lower() or mt["name"].lower() in ft.lower()
                   for ft in body.focus_topics)
        ]
    if not focus_mt_ids:
        focus_mt_ids = [mt["id"] for mt in all_minor_topics]

    nb_prev = db.get_previously_answered_questions(focus_mt_ids)
    nb_wrong_all: list = []
    nb_correct_texts: list = []
    seen_nb_wrong: set = set()
    seen_nb_correct: set = set()
    for tid in focus_mt_ids:
        for wq in nb_prev.get(tid, {}).get("wrong", []):
            k = wq["text"].strip().lower()
            if k not in seen_nb_wrong:
                seen_nb_wrong.add(k)
                nb_wrong_all.append(wq)
        for t in nb_prev.get(tid, {}).get("correct_texts", []):
            k = t.strip().lower()
            if k not in seen_nb_correct:
                seen_nb_correct.add(k)
                nb_correct_texts.append(t)

    nb_avoid_block = ""
    if nb_correct_texts:
        nb_avoid_block = (
            "\n\nQUESTIONS TO AVOID — do NOT generate these or similar questions "
            "(already answered correctly):\n"
            + "\n".join(f"- {t}" for t in nb_correct_texts[:20])
        )
    nb_retest_block = ""
    if nb_wrong_all:
        nb_retest_block = (
            "\n\nCONCEPTS TO RETEST — student previously got these WRONG, generate differently worded questions:\n"
            + "\n".join(f"- {wq['text']}" for wq in nb_wrong_all[:10])
        )

    # ── Build mode-specific focus instruction ─────────────────────────────────
    # ── Focus modes (multi-select) ────────────────────────────────────────────
    # `modes` is the new multi-select; fall back to the legacy single `mode`.
    # Empty / {"mixed"} → no targeting (balanced review).
    modes = set(m for m in (body.modes or ([body.mode] if body.mode else [])) if m and m != "mixed")
    want_weak     = "weakest" in modes or "spaced" in modes
    want_untested = "untested" in modes
    want_bloom    = "bloom" in modes
    inject_retests = want_weak   # weakest/spaced → retest actually-wrong questions

    # Untested-only must SOLELY cover never-quizzed ground. Drop the "retest these
    # wrong concepts" block — those are by definition already-tested topics.
    if want_untested and not want_weak:
        nb_retest_block = ""

    # ── Topic-anchored targeting (the precise path) ───────────────────────────
    # If the selected PDF(s) are manually tagged with their topic, we KNOW exactly
    # which micro-topics they cover — no keyword guessing. Targeting then reads
    # straight from those topics' micro-topics + your performance data.
    selected_source_ids = body.source_ids or [s["id"] for s in sources]
    tagged_topic_ids = db.get_source_topic_ids(selected_source_ids)
    precise = bool(tagged_topic_ids)
    if precise:
        scope_topics = db.get_minor_topics_for_topics(tagged_topic_ids)
    else:
        # Fallback: unit-wide stats (legacy behaviour for untagged PDFs).
        scope_topics = db.get_all_minor_topics(unit_id=notebook_unit_id) if notebook_unit_id else all_minor_topics
    unit_topics = scope_topics

    def _dedup_names(seq):
        seen, out = set(), []
        for x in seq:
            k = (x or "").strip().lower()
            if k and k not in seen:
                seen.add(k)
                out.append(x)
        return out

    # Classify every in-scope micro-topic by the 10-question mastery rule. Targets
    # are everything NOT yet proven strong — so a 100%-from-1-question topic stays in
    # the pool (tier "building") until it has 10 questions at >=70%.
    def _qc(m): return m.get("question_count") or 0
    for m in unit_topics:
        m["_tier"] = _topic_tier(_qc(m), m.get("accuracy"))

    # Genuinely weak (<70%), ABSOLUTE WEAKEST first — these are severity-weighted.
    strict_weak = sorted(
        [m for m in unit_topics if m["_tier"] == "weak"],
        key=lambda m: (m["accuracy"], -_qc(m)),
    )
    # Building = >=70% but under 10 questions: looks good, not yet proven → keep testing.
    building = sorted(
        [m for m in unit_topics if m["_tier"] == "building"],
        key=lambda m: (_qc(m), -(m.get("accuracy") or 0)),   # fewest questions first
    )
    untested = [m for m in unit_topics if m["_tier"] == "untested"]
    # Spaced-rep reviews: proven-strong topics past their next_due date re-enter
    # the pool until they pass a review. Most overdue first.
    due_topics = sorted(
        [m for m in unit_topics if m.get("due") and m["_tier"] in ("strong", "mastered")],
        key=lambda m: m.get("next_due") or "",
    )

    # Weakest-fill: weak topics with accuracy, weakest first (drilled hardest).
    _seen_wf, weak_fill = set(), []
    for m in strict_weak:
        k = (m["name"] or "").strip().lower()
        if k and k not in _seen_wf:
            _seen_wf.add(k)
            weak_fill.append((m["name"], m["accuracy"]))
    weak_fill_names    = [n for n, _ in weak_fill]
    weak_fill_labelled = [f"{n} ({round(a)}%)" for n, a in weak_fill]
    weak_names         = weak_fill_names
    untested_names     = _dedup_names(m["name"] for m in untested)
    building_names     = _dedup_names(m["name"] for m in building)
    due_names          = _dedup_names(m["name"] for m in due_topics)
    # "Unproven new ground" = never-quizzed + still-being-proven (flat-weight bucket).
    new_ground_names   = _dedup_names(untested_names + building_names)

    focus_active = want_untested or want_weak
    # Nothing to do only when EVERY in-scope topic is already proven strong/mastered
    # (>=10 questions at >=70%) AND none of them is due for review.
    if focus_active and not weak_fill_names and not new_ground_names and not due_names:
        scope_word = "this PDF's topic" if precise else "this unit"
        raise HTTPException(
            status_code=400,
            detail=f"Every micro-topic in {scope_word} is now proven strong (>=10 questions at "
                   ">=70%) and nothing is due for review. Nice work — pick a different PDF to keep going.",
        )

    # ── Post-gen topic guard for untested mode ────────────────────────────────
    # Untested mode covers new ground first, then the student's ABSOLUTE weakest
    # topics. So we keep untested + weak labels and DROP only MASTERED topics
    # (already quizzed at ≥70%) — never waste a question on mastered ground.
    def _nrm_topic_name(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", (s or "").lower()).strip()

    mastered_topic_norms = set()   # proven strong (>=10 Q, >=70%) → drop
    keep_topic_norms     = set()   # untested / weak / building → keep
    mastered_names_in_pdf = []
    if focus_active:
        # Scoped to the tagged topic when precise; unit-wide otherwise. Topics due
        # for spaced-rep review count as targets — their questions must be KEPT,
        # not dropped as "mastered".
        for m in scope_topics:
            nm = _nrm_topic_name(m["name"])
            if not nm:
                continue
            tier = _topic_tier(m.get("question_count") or 0, m.get("accuracy"))
            if _tier_is_target(tier, due=bool(m.get("due"))):
                keep_topic_norms.add(nm)       # untested / weak / building / due → keep
            else:
                mastered_topic_norms.add(nm)   # strong / mastered (not due) → drop
        # A name that is a target in any row always wins "keep".
        mastered_topic_norms -= keep_topic_norms
        # Proven-strong topics this PDF touches → the "do NOT ask" hint for the fallback prompt.
        mastered_names = [m["name"] for m in scope_topics
                          if not _tier_is_target(_topic_tier(m.get("question_count") or 0, m.get("accuracy")),
                                                 due=bool(m.get("due")))]
        mastered_names_in_pdf = _topics_covered_by_text(mastered_names, combined_text)[:80]

    def _soft_in(nq: str, names: set) -> bool:
        """nq matches a name exactly, or by containment where the shorter string is
        at least 70% the length of the longer — so 'monosaccharide' matches
        'monosaccharides' but 'peritoneum' does NOT match 'parietal peritoneum'."""
        if nq in names:
            return True
        for n in names:
            if nq in n or n in nq:
                short, long = (nq, n) if len(nq) <= len(n) else (n, nq)
                if long and len(short) / len(long) >= 0.70:
                    return True
        return False

    def _question_should_drop(label: str) -> bool:
        """Decide if a generated question is off-target for the combined focus.
        Keep untested + weak topics; drop mastered. In PRECISE mode (PDF tagged with
        its topic) also drop anything that isn't one of that topic's keep micro-topics
        — so a stray off-topic question can't slip in."""
        nq = _nrm_topic_name(label)
        if not nq:
            return False                       # unlabelled → keep (it's from the PDF)
        if _soft_in(nq, keep_topic_norms):
            return False                       # untested/weak → keep
        if precise:
            return True                        # tagged topic: anything else is off-target → drop
        return _soft_in(nq, mastered_topic_norms)  # fallback: drop only known-mastered

    # Resolve each question to the CORRECT micro-topic id WITHIN scope, so a same-named
    # micro-topic in another subject (e.g. two "Lymphatic System" topics) can't steal the
    # attribution at save time. In precise mode `scope_topics` is just the tagged topic's
    # micro-topics, so the match is unambiguous.
    _scope_id_by_norm: dict = {}
    for _m in scope_topics:
        _nm = _nrm_topic_name(_m["name"])
        if _nm and _nm not in _scope_id_by_norm:
            _scope_id_by_norm[_nm] = _m["id"]

    def _resolve_scope_topic_id(label: str):
        nq = _nrm_topic_name(label)
        if not nq:
            return None
        if nq in _scope_id_by_norm:
            return _scope_id_by_norm[nq]
        for nm, tid in _scope_id_by_norm.items():
            if nq in nm or nm in nq:
                short, long = (nq, nm) if len(nq) <= len(nm) else (nm, nq)
                if long and len(short) / len(long) >= 0.70:
                    return tid
        return None

    def _attach_topic_ids(qs: list) -> list:
        for q in qs:
            q["minor_topic_id"] = _resolve_scope_topic_id(q.get("minor_topic"))
        return qs

    focus_instruction = ""
    target_lines = []
    if precise and focus_active:
        # PRECISE PATH — the PDF is tagged with its topic, so we compute an EXACT
        # per-topic question budget weighted by severity (topics closest to 0% get the
        # most), and hand the model those counts. No off-topic drift, no mastered topics.
        # Reviews get a bigger slice of each quiz in the final 10 days before the
        # unit's exam — the compressed schedule needs the throughput.
        due_share = 0.25
        if notebook_unit_id:
            conn = db.get_conn()
            u = conn.execute("SELECT exam_date FROM units WHERE id = ?",
                             (notebook_unit_id,)).fetchone()
            conn.close()
            if u and u["exam_date"]:
                try:
                    days_to_exam = (date.fromisoformat(u["exam_date"]) - date.today()).days
                    if 0 < days_to_exam <= 10:
                        due_share = 0.4
                except ValueError:
                    pass
        allocation = _allocate_quiz_questions(weak_fill, untested_names, building_names,
                                              due=due_names, total=body.n_questions,
                                              due_share=due_share)
        if allocation:
            acc_by_name   = {n: a for n, a in weak_fill}
            building_set  = {n.strip().lower() for n in building_names}
            due_set       = {n.strip().lower() for n in due_names}
            lines = []
            for name, count in allocation:
                if name in acc_by_name:
                    tag = f"{round(acc_by_name[name])}% — weak, drill hardest"
                elif name.strip().lower() in due_set:
                    tag = "review — previously mastered, check retention"
                elif name.strip().lower() in building_set:
                    tag = "needs more practice to prove mastery"
                else:
                    tag = "untested — new ground"
                lines.append(f"{name} ({tag}): {count} question{'s' if count != 1 else ''}")
            focus_instruction = (
                "\nQUESTION QUOTA (STRICT) — This quiz drills the student's weakest areas hardest and "
                "keeps testing topics that aren't yet proven. Generate EXACTLY the stated number of "
                "questions for each micro-topic — no more, no fewer. The weakest (closest-to-0%) topics "
                "deliberately get several questions each; honour those large counts in full. Every "
                "question must be answered strictly from THIS PDF's material and must NOT be about any "
                "topic outside this list:\n"
                + "\n".join(f"- {l}" for l in lines)
                + "\n\nBefore returning, CHECK that your question counts per micro-topic match the "
                "quota above, especially the high-count weakest topics."
            )
    elif focus_active:
        # FALLBACK (untagged PDF) — generate straight from the PDF, weighting the
        # student's weakest topics by severity; never on already-mastered topics.
        weak_hint = ""
        if weak_fill_labelled:
            weak_hint = (
                "\n\nThe student's WEAKEST topics (with accuracy). Spend the MOST questions on the "
                "ones closest to 0%, fewer as the % rises:\n- " + "\n- ".join(weak_fill_labelled[:40])
            )
        building_hint = ""
        if building_names:
            building_hint = (
                "\n\nNOT-YET-PROVEN topics (scored well but on too few questions — keep testing them "
                "to confirm real understanding):\n- " + "\n- ".join(building_names[:40])
            )
        review_hint = ""
        if due_names:
            review_hint = (
                "\n\nDUE FOR REVIEW — previously mastered topics being checked for retention; "
                "ask 1-2 checking questions each:\n- " + "\n- ".join(due_names[:20])
            )
        avoid_block = ""
        if mastered_names_in_pdf:
            avoid_block = (
                "\n\nALREADY-PROVEN STRONG — do NOT ask about any of these (>=10 questions at "
                "≥70%):\n- " + "\n- ".join(mastered_names_in_pdf)
            )
        focus_instruction = (
            "\nPRIORITY — Generate questions ONLY about concepts that THIS notebook's PDF "
            "material actually teaches. Use ONLY the PDF content below — do NOT bring in "
            "outside facts or topics that aren't in this material. Concentrate on the student's "
            "WEAKEST topics (those closest to 0% get the most questions); also cover never-quizzed "
            "new ground and keep testing not-yet-proven topics. Skip anything already proven strong "
            "unless it is listed as due for review."
            + weak_hint + building_hint + review_hint + avoid_block
        )
    elif want_weak and weak_names:
        target_lines.append(
            "WEAK TOPICS (you scored low here — ask harder questions and different angles "
            "than before, probe the underlying concept): " + ", ".join(weak_names[:25])
        )
    if target_lines and not focus_instruction:
        focus_instruction = (
            "\nPRIORITY — every question MUST be about one of the topics listed below, "
            "using THIS notebook's material. Do NOT ask about anything outside this list, "
            "and do NOT ask easy/obvious questions on topics already mastered:\n"
            + "\n".join(f"- {l}" for l in target_lines)
        )
    elif not focus_instruction and not focus_active and body.focus_topics:
        names = ", ".join(body.focus_topics)
        focus_instruction = f"\nPRIORITY: Focus ALL questions on these specific topics from the session focus: {names}. Every question must directly relate to one of these topics."

    if want_bloom:
        # Bias toward the Bloom level with the lowest accuracy (orthogonal to topic focus).
        conn = db.get_conn()
        rows = conn.execute("""
            SELECT bloom_level,
                   ROUND(100.0 * SUM(correct_answer = user_answer) / COUNT(*), 1) AS acc,
                   COUNT(*) AS total
            FROM questions WHERE bloom_level IS NOT NULL
            GROUP BY bloom_level
        """).fetchall()
        conn.close()
        if rows:
            worst = min(rows, key=lambda r: r["acc"] if r["total"] >= 3 else 999)
            focus_instruction += (
                f"\nBLOOM FOCUS: weight questions toward the '{worst['bloom_level']}' level — "
                f"your lowest-accuracy cognitive level ({worst['acc']}%)."
            )

    mt_names = list({mt["name"] for mt in all_minor_topics})
    mt_context = ""
    if mt_names:
        mt_context = (
            "\n\nKnown minor topics in the study tracker (use these for minor_topic field):\n"
            + "\n".join(f"- {n}" for n in mt_names[:60])
        )

    # Past paper style examples — strictly scoped to the notebook's unit so
    # quizzes are influenced ONLY by past papers from the same unit.
    past_examples = db.get_past_paper_examples(unit_id=notebook_unit_id)
    style_context = _build_style_context(past_examples, n=5)

    # Single combined focus: untested + weakest (drop mastered), weighted by severity.
    if focus_active:
        nb_priority_block = (
            "\n\nPRIORITY ORDER:"
            "\n1. EVERY question must come from a concept actually taught in THIS PDF's material"
            "\n2. WEIGHT BY SEVERITY — the student's weakest topics (closest to 0%) get the MOST "
            "questions; spend fewer as accuracy rises. Also cover untested (new-ground) topics."
            "\n3. NEVER ask about already-mastered topics (≥70%), and NEVER repeat a seen question"
        )
    else:
        nb_priority_block = (
            "\n\nPRIORITY ORDER:"
            "\n1. UNTESTED topics first — generate questions on topics the student has never been quizzed on"
            "\n2. WEAK topics next — generate questions on concepts the student previously got wrong"
            "\n3. NEVER repeat questions the student already answered correctly"
        )

    # Scale content window: give more text when there are multiple PDFs.
    text_limit = max(12000, len(sources) * 6000)

    def _build_prompt(n: int, bt: str, extra_avoid: list | None = None) -> str:
        bloom_instr = _bloom_type_instruction(bt)
        fmt_block   = _quiz_format_prompt(body.question_format, n)
        avoid = nb_avoid_block
        if extra_avoid:
            avoid += (
                "\n\nALSO do NOT repeat or rephrase any of these questions already "
                "generated in this quiz:\n"
                + "\n".join(f"- {t}" for t in extra_avoid[-25:])
            )
        return (
            f"Using the study material below, {fmt_block}"
            f"{focus_instruction}{bloom_instr}{nb_priority_block}{avoid}{nb_retest_block}"
            f"{style_context}{mt_context}\n\n"
            f"STUDY MATERIAL:\n{combined_text[:text_limit]}\n\nReturn ONLY the JSON array, no other text."
        )

    # ── Hard repeat-prevention (parity with focus-quiz) ───────────────────────
    # Seed the de-dup set with the fingerprint of EVERY question already answered
    # correctly — these must never be served again, no matter how the model phrases
    # them. The soft "avoid" prompt only fits ~20; this catches the other hundreds.
    #
    # CRITICAL: seed from ALL correct texts in the unit (independent of
    # minor_topic_id), not just nb_correct_texts. Questions saved with a NULL
    # minor_topic (AI label didn't resolve) are invisible to the topic-keyed
    # read-back — and were exactly the ones leaking back as repeats.
    # For untested-only, seed from EVERY question ever asked (right or wrong) — an
    # untested quiz must not resurface anything already seen. Other modes keep the
    # "only re-block mastered (correct) questions" behaviour.
    all_correct_texts = db.get_correct_question_texts(
        unit_id=notebook_unit_id, notebook_id=notebook_id,
        correct_only=not focus_active,
    )
    # Union with the topic-scoped set (belt and braces).
    confident_texts = set(all_correct_texts) | set(nb_correct_texts)
    seen_fps: list = [_q_fingerprint(t) for t in confident_texts]
    generated_texts: list = []
    print(f"[nb-quiz] repeat-filter seeded with {len(seen_fps)} prior questions "
          f"(focus_active={focus_active}, topic-linked={len(nb_correct_texts)}, "
          f"unit-wide={len(all_correct_texts)})")

    def _generate_filtered(n_target: int, bt: str) -> list:
        """Closed-loop: keep generating until n_target NON-repeat questions are
        collected (or the model runs dry). Drops anything matching a
        previously-correct question or one already produced this quiz."""
        bt_norm = bt if bt in ("recall", "application", "integration") else None
        collected: list = []
        MAX_ATTEMPTS = 2
        for attempt in range(MAX_ATTEMPTS):
            need = n_target - len(collected)
            if need <= 0:
                break
            want = need + 3
            raw = _run_quiz_generation(
                _build_prompt(want, bt, extra_avoid=generated_texts),
                max_tokens=8192, n_questions=want,
            )
            batch = _normalise_questions(raw, bt_norm)
            added = 0
            dropped_mastered = 0
            for q in batch:
                if len(collected) >= n_target:
                    break
                text = (q.get("text") or "").strip()
                if not text or _is_repeat(text, seen_fps):
                    continue
                # Combined focus: keep untested + weak; drop mastered, and (precise
                # mode) anything off the tagged topic.
                if focus_active and _question_should_drop(q.get("minor_topic")):
                    dropped_mastered += 1
                    continue
                seen_fps.append(_q_fingerprint(text))
                generated_texts.append(text)
                collected.append(q)
                added += 1
            print(f"[nb-quiz] {bt} attempt {attempt+1}: asked {want}, "
                  f"model gave {len(batch)}, kept {added}, dropped_mastered={dropped_mastered} "
                  f"(total {len(collected)}/{n_target})")
            if added == 0:
                break                              # nothing fresh left — stop spending calls
        return collected

    import random

    def _untested_empty_guard(qs: list) -> None:
        """Untested-only: if every candidate was filtered out as already-tested or
        already-seen, the chosen PDF has no untested material left — tell the user
        plainly instead of returning an empty quiz."""
        if focus_active and not qs:
            raise HTTPException(
                status_code=400,
                detail="This PDF doesn't appear to contain any untested material — every concept "
                       "it covers has already been quizzed. Pick a different PDF, or try the "
                       "Weakest topics focus.",
            )

    # ── Split mode: balanced recall + application, both repeat-filtered ───────
    if body.bloom_type == "split":
        n_recall = body.recall_count if body.recall_count > 0 else body.n_questions // 2
        n_applic = body.application_count if body.application_count > 0 else body.n_questions - n_recall
        merged = _generate_filtered(n_recall, "recall") + _generate_filtered(n_applic, "application")
        _untested_empty_guard(merged)
        random.shuffle(merged)
        return {"questions": _attach_topic_ids(merged)}

    # ── Single call (recall / application / mixed) ────────────────────────────
    questions = _generate_filtered(body.n_questions, body.bloom_type)
    _untested_empty_guard(questions)
    random.shuffle(questions)
    return {"questions": _attach_topic_ids(questions)}


@router.post("/api/notebooks/submit-quiz")
def submit_notebook_quiz(body: SubmitQuizIn):
    conn = db.get_conn()

    # Resolve unit_id: prefer explicit, fall back to the notebook's unit
    unit_id = body.unit_id
    if not unit_id:
        nb_row = conn.execute(
            "SELECT unit_id FROM notebooks WHERE id = ?", (body.notebook_id,)
        ).fetchone()
        if nb_row:
            unit_id = nb_row["unit_id"]

    # Build unit-scoped minor-topic name → id map (exact match first, then global)
    if unit_id:
        mt_rows = conn.execute("""
            SELECT mt.id, mt.name
            FROM   minor_topics mt
            JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
            JOIN   topics   t ON lo.topic_id  = t.id
            JOIN   subjects s ON t.subject_id = s.id
            WHERE  s.unit_id = ?
        """, (unit_id,)).fetchall()
    else:
        mt_rows = conn.execute("SELECT id, name FROM minor_topics").fetchall()
    mt_name_to_id = {row["name"].lower(): row["id"] for row in mt_rows}
    # Punctuation-stripped map for resilient matching when Claude's spelling drifts
    def _nrm_topic(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", (s or "").lower()).strip()
    mt_norm_to_id = {_nrm_topic(row["name"]): row["id"] for row in mt_rows}
    conn.close()

    def _resolve_topic_id(name: str):
        """Exact → normalised → containment fuzzy. Returns id or None.
        Critical for right/wrong tracking: a question saved with no topic link
        can never be retested or avoided."""
        if not name:
            return None
        mt_id = mt_name_to_id.get(name.lower())
        if mt_id is not None:
            return mt_id
        nq = _nrm_topic(name)
        mt_id = mt_norm_to_id.get(nq)
        if mt_id is not None:
            return mt_id
        for norm_name, tid in mt_norm_to_id.items():
            if nq and (nq in norm_name or norm_name in nq):
                return tid
        return None

    session_id = db.create_session(body.session_name, "notebook", None, None, notebook_id=body.notebook_id)
    correct = 0
    for q in body.questions_with_answers:
        # Prefer the micro-topic id resolved at generation time (unambiguous, scoped to
        # the quiz's tagged topic); only fall back to name resolution if it's absent.
        mt_id = q.minor_topic_id or _resolve_topic_id(q.minor_topic)
        db.create_question(
            session_id,
            q.text, q.option_a, q.option_b, q.option_c, q.option_d,
            q.correct_answer, q.user_answer,
            q.bloom_level, None, mt_id,
        )
        if q.user_answer == q.correct_answer:
            correct += 1

    # Spaced repetition: grade due reviews / schedule newly graduated topics.
    # Never let scheduling break a result save.
    try:
        db.schedule_after_session(session_id)
    except Exception as exc:
        print(f"[spaced-rep] scheduling failed for session {session_id}: {exc}")

    return {
        "session_id": session_id,
        "correct":    correct,
        "total":      len(body.questions_with_answers),
    }
