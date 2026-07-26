"""Quiz history queries: session performance, repeat-question exclusion,
wrong-question (mistakes) retrieval, and source resolution for topics."""

import json

from datetime import date, timedelta

from .core import get_conn

# Double-pass mistake resolution: a corrected mistake must be answered correctly
# AGAIN at least this many days later before it leaves the bank — one correct
# answer right after seeing the explanation proves nothing about retention.
_CONFIRM_GAP_DAYS = 4
# Corrections made before the rule existed are grandfathered (single pass
# suffices) — otherwise ~400 long-corrected mistakes flood back as confirmation
# checks. Topic-level spaced repetition catches decay on that older ground.
_DOUBLE_PASS_SINCE = date(2026, 7, 2)


# ── Notebook Quiz Session Performance ────────────────────────────────────────

def get_notebook_quiz_sessions(unit_id=None):
    """Return notebook quiz sessions with per-session accuracy and question detail."""
    conn = get_conn()
    where  = "WHERE nb.unit_id = ?" if unit_id else "WHERE qs.source_type = 'notebook'"
    params = [unit_id] if unit_id else []
    rows = conn.execute(f"""
        SELECT qs.id AS session_id,
               qs.name AS session_name,
               qs.created_at,
               nb.id   AS notebook_id,
               nb.name AS notebook_name,
               COUNT(q.id) AS total,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct
        FROM   quiz_sessions qs
        JOIN   notebooks nb ON qs.notebook_id = nb.id
        LEFT   JOIN questions q ON q.session_id = qs.id
        {where}
        GROUP  BY qs.id
        ORDER  BY qs.created_at DESC
    """, params).fetchall()

    session_ids = [r["session_id"] for r in rows]
    questions_by_session = {}
    if session_ids:
        ph = ",".join("?" * len(session_ids))
        qrows = conn.execute(f"""
            SELECT q.session_id, q.text, q.correct_answer, q.user_answer, q.bloom_level,
                   mt.name AS minor_topic_name
            FROM   questions q
            LEFT   JOIN minor_topics mt ON q.minor_topic_id = mt.id
            WHERE  q.session_id IN ({ph})
            ORDER  BY q.id
        """, session_ids).fetchall()
        for qr in qrows:
            sid = qr["session_id"]
            questions_by_session.setdefault(sid, []).append({
                "text":             qr["text"],
                "correct_answer":   qr["correct_answer"],
                "user_answer":      qr["user_answer"],
                "correct":          qr["correct_answer"] == qr["user_answer"],
                "bloom_level":      qr["bloom_level"],
                "minor_topic_name": qr["minor_topic_name"],
            })

    conn.close()
    result = []
    for r in rows:
        row = dict(r)
        total = row["total"] or 0
        correct = row["correct"] or 0
        row["accuracy"]   = round(correct / total * 100, 1) if total else None
        row["questions"]  = questions_by_session.get(row["session_id"], [])
        result.append(row)
    return result



def get_correct_question_texts(unit_id=None, notebook_id=None, correct_only=True) -> list:
    """Return distinct question texts the student has already seen, independent of
    minor_topic linkage.

    `correct_only=True`  → only texts answered correctly (default; used to never
                           re-serve mastered questions).
    `correct_only=False` → EVERY text ever asked (right or wrong). Used by the
                           "untested" focus, where any previously-seen question —
                           regardless of correctness — must not reappear.

    Repeat-prevention must not depend on `minor_topic_id`: when an AI-assigned
    topic label fails to resolve, the question is stored with minor_topic_id=NULL
    and becomes invisible to get_previously_answered_questions — which let
    already-seen questions slip back into new quizzes. This pulls texts via BOTH
    the session's notebook→unit and the question's minor_topic→unit, so NULL-topic
    questions are still caught.

    Scope: questions in the given unit (preferred) or notebook. With neither,
    falls back to the entire history (safe for de-dup — only ever over-includes).
    """
    conn = get_conn()
    base = """
        SELECT DISTINCT q.text
        FROM   questions q
        JOIN   quiz_sessions s   ON q.session_id   = s.id
        LEFT   JOIN notebooks  nb ON s.notebook_id  = nb.id
        LEFT   JOIN minor_topics mt ON q.minor_topic_id = mt.id
        LEFT   JOIN learning_outcomes lo ON mt.outcome_id = lo.id
        LEFT   JOIN topics   t   ON lo.topic_id    = t.id
        LEFT   JOIN subjects sub ON t.subject_id   = sub.id
        WHERE  1=1
    """
    params: list = []
    if correct_only:
        base += " AND q.correct_answer = q.user_answer"
    if unit_id is not None:
        base += " AND (nb.unit_id = ? OR sub.unit_id = ?)"
        params += [unit_id, unit_id]
    elif notebook_id is not None:
        base += " AND s.notebook_id = ?"
        params.append(notebook_id)
    rows = conn.execute(base, params).fetchall()
    conn.close()
    return [r["text"] for r in rows]


def get_tested_minor_topic_names(unit_id=None) -> list:
    """Names of minor topics that have been quizzed at least once (>=1 answered
    question), scoped to a unit. Used by the 'untested' focus to hard-drop any
    generated question whose topic has already been tested."""
    conn = get_conn()
    unit_filter = "AND s.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    rows = conn.execute(f"""
        SELECT mt.name, COUNT(q.id) AS qc
        FROM   minor_topics mt
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  1=1 {unit_filter}
        GROUP  BY mt.id
        HAVING qc > 0
    """, params).fetchall()
    conn.close()
    return [r["name"] for r in rows]


def get_previously_answered_questions(minor_topic_ids: list) -> dict:
    """Return {topic_id: {"wrong": [q_dict, ...], "correct_texts": [str, ...]}}
    for each minor topic. 'wrong' contains full question dicts for re-testing.
    'correct_texts' contains question texts already answered correctly (to avoid repeating).
    """
    if not minor_topic_ids:
        return {}
    conn = get_conn()
    ph = ",".join("?" * len(minor_topic_ids))
    rows = conn.execute(f"""
        SELECT q.minor_topic_id, q.text, q.option_a, q.option_b, q.option_c, q.option_d,
               q.correct_answer, q.user_answer, q.bloom_level, mt.name AS minor_topic_name,
               (q.correct_answer = q.user_answer) AS was_correct
        FROM questions q
        JOIN minor_topics mt ON q.minor_topic_id = mt.id
        JOIN quiz_sessions qs ON q.session_id = qs.id
        WHERE q.minor_topic_id IN ({ph})
          AND qs.source_type != 'seed'
        ORDER BY q.created_at DESC
    """, list(minor_topic_ids)).fetchall()
    conn.close()

    result = {tid: {"wrong": [], "correct_texts": []} for tid in minor_topic_ids}
    seen_wrong_texts = set()
    seen_correct_texts = set()
    for r in rows:
        tid = r["minor_topic_id"]
        text_key = r["text"].strip().lower()
        if not r["was_correct"]:
            if text_key not in seen_wrong_texts:
                seen_wrong_texts.add(text_key)
                result[tid]["wrong"].append({
                    "text": r["text"], "option_a": r["option_a"], "option_b": r["option_b"],
                    "option_c": r["option_c"], "option_d": r["option_d"],
                    "correct_answer": r["correct_answer"], "explanation": "",
                    "bloom_level": r["bloom_level"], "minor_topic": r["minor_topic_name"],
                })
        else:
            if text_key not in seen_correct_texts:
                seen_correct_texts.add(text_key)
                result[tid]["correct_texts"].append(r["text"])
    return result


def get_wrong_questions(unit_id=None, subject_id=None, topic_id=None,
                        only_unresolved=True, include_waiting=False) -> list:
    """The student's mistakes — questions they answered wrong — as full MCQ dicts
    ready to be re-served as a review quiz.

    Dedupes by question text (case/space-insensitive), keeping the MOST RECENT
    attempt's fields. Resolution uses the DOUBLE-PASS rule: one correct re-answer
    is not enough (short-term memory masquerading as learning) — a mistake only
    resolves after two correct answers with the second at least
    ``_CONFIRM_GAP_DAYS`` days after the first. A wrong answer at any point
    resets the counter. Each dict carries a ``status``:
      unresolved — latest attempt was wrong → quiz it
      confirm    — corrected once, gap elapsed → quiz it to confirm the fix held
      waiting    — corrected once, still inside the gap → hidden from quizzes
                   (returned only with ``include_waiting=True``)
      resolved   — confirmed fix (only with ``only_unresolved=False``)

    ``only_unresolved=False`` returns every question ever answered wrong even if
    since confirmed.

    Subject/topic names are carried via BOTH the direct outcome path and the
    minor-topic path (see question-subject-topic-linkage memory) so scope filters
    work no matter which link a question has. Seed sessions are excluded.

    Each dict carries the quiz fields (text, option_a..d, correct_answer,
    bloom_level, minor_topic, minor_topic_id) plus subject_name/topic_name,
    times_wrong (how many attempts were wrong) and last_seen.
    """
    conn = get_conn()
    sql = """
        SELECT q.text, q.option_a, q.option_b, q.option_c, q.option_d,
               q.correct_answer, q.user_answer, q.bloom_level, q.created_at,
               q.minor_topic_id,
               mt.name                   AS minor_topic_name,
               COALESCE(t.id,   t2.id)   AS topic_id,
               COALESCE(t.name, t2.name) AS topic_name,
               COALESCE(s.id,   s2.id)   AS subject_id,
               COALESCE(s.name, s2.name) AS subject_name
        FROM   questions q
        JOIN   quiz_sessions qs ON q.session_id = qs.id
        LEFT   JOIN learning_outcomes lo  ON q.outcome_id     = lo.id
        LEFT   JOIN topics   t   ON lo.topic_id  = t.id
        LEFT   JOIN subjects s   ON t.subject_id = s.id
        LEFT   JOIN minor_topics mt       ON q.minor_topic_id = mt.id
        LEFT   JOIN learning_outcomes lo2 ON mt.outcome_id    = lo2.id
        LEFT   JOIN topics   t2  ON lo2.topic_id = t2.id
        LEFT   JOIN subjects s2  ON t2.subject_id = s2.id
        LEFT   JOIN notebooks nb ON qs.notebook_id = nb.id
        WHERE  qs.source_type != 'seed'
    """
    params: list = []
    if unit_id is not None:
        sql += " AND (s.unit_id = ? OR s2.unit_id = ? OR nb.unit_id = ?)"
        params += [unit_id, unit_id, unit_id]
    if subject_id is not None:
        sql += " AND (s.id = ? OR s2.id = ?)"
        params += [subject_id, subject_id]
    if topic_id is not None:
        sql += " AND (t.id = ? OR t2.id = ?)"
        params += [topic_id, topic_id]
    sql += " ORDER BY q.created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    # Dedupe by text; rows are newest-first so the FIRST time we see a text is
    # its latest attempt (kept as the representative MCQ). All attempts are
    # collected to run the double-pass resolution state machine.
    seen: dict = {}
    for r in rows:
        key = r["text"].strip().lower()
        entry = seen.setdefault(key, {"q": r, "attempts": []})
        entry["attempts"].append((r["created_at"], r["correct_answer"] != r["user_answer"]))

    today = date.today()
    out = []
    for entry in seen.values():
        attempts = sorted(entry["attempts"])           # chronological
        times_wrong = sum(1 for _, wrong in attempts if wrong)
        if times_wrong == 0:
            continue  # never wrong → not a mistake
        last_wrong_i = max(i for i, (_, wrong) in enumerate(attempts) if wrong)
        fixes = [ts for ts, _ in attempts[last_wrong_i + 1:]]  # corrects since last wrong
        if not fixes:
            status = "unresolved"
        else:
            first_fix = date.fromisoformat(fixes[0][:10])
            confirm_from = first_fix + timedelta(days=_CONFIRM_GAP_DAYS)
            if first_fix < _DOUBLE_PASS_SINCE:
                status = "resolved"   # grandfathered: corrected before the rule existed
            elif any(date.fromisoformat(ts[:10]) >= confirm_from for ts in fixes[1:]):
                status = "resolved"   # second correct answer after the gap — fix confirmed
            elif today >= confirm_from:
                status = "confirm"    # gap elapsed — re-quiz to confirm the fix held
            else:
                status = "waiting"    # corrected recently — sit out the gap
        if only_unresolved:
            if status == "resolved":
                continue
            if status == "waiting" and not include_waiting:
                continue
        r = entry["q"]
        out.append({
            "status":         status,
            "text":           r["text"],
            "option_a":       r["option_a"],
            "option_b":       r["option_b"],
            "option_c":       r["option_c"],
            "option_d":       r["option_d"],
            "correct_answer": r["correct_answer"],
            "explanation":    "",
            "bloom_level":    r["bloom_level"] or "recall",
            "minor_topic":    r["minor_topic_name"],
            "minor_topic_id": r["minor_topic_id"],
            "subject_id":     r["subject_id"],
            "subject_name":   r["subject_name"] or "Uncategorised",
            "topic_id":       r["topic_id"],
            "topic_name":     r["topic_name"] or "Uncategorised",
            "times_wrong":    times_wrong,
            "last_seen":      r["created_at"],
        })
    # Confirmation checks first (quick wins that clear the bank for good), then
    # the most-frequently-missed, then the most recent misses.
    out.sort(key=lambda q: (q["status"] == "confirm", q["times_wrong"], q["last_seen"]),
             reverse=True)
    return out


def get_bloom_accuracy_per_minor_topic(minor_topic_ids: list) -> dict:
    """Return {minor_topic_id: {"recall": {total, correct, accuracy}, "application": {...}}}
    for the supplied topic IDs. Only counts recall and application (never integration).
    Missing bloom level → untested (accuracy = None).
    """
    if not minor_topic_ids:
        return {}
    conn = get_conn()
    ph = ",".join("?" * len(minor_topic_ids))
    rows = conn.execute(f"""
        SELECT q.minor_topic_id,
               q.bloom_level,
               COUNT(*) AS total,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct
        FROM   questions q
        WHERE  q.minor_topic_id IN ({ph})
          AND  q.bloom_level IN ('recall', 'application')
        GROUP  BY q.minor_topic_id, q.bloom_level
    """, list(minor_topic_ids)).fetchall()
    conn.close()

    result = {tid: {} for tid in minor_topic_ids}
    for r in rows:
        tid   = r["minor_topic_id"]
        bl    = r["bloom_level"]
        total = r["total"]
        correct = r["correct"]
        result[tid][bl] = {
            "total":    total,
            "correct":  correct,
            "accuracy": round(correct / total * 100, 1) if total else None,
        }
    return result


def _filename_keywords(name: str) -> set:
    """Return meaningful lowercase words from a PDF filename for fuzzy matching."""
    import re
    stem = re.sub(r'\.pdf$', '', name, flags=re.IGNORECASE)
    words = set(re.split(r'[^a-z0-9]+', stem.lower()))
    stopwords = {"pdf", "the", "of", "and", "study", "guide", "for", "a", "an",
                 "mhhs", "mhhs1002", "mhhs1001", "week", "system", "systems",
                 "w10", "w11", "w9", "l19", "l20", "2026", "2025", "2024", "s1", "s2", ""}
    return words - stopwords


def _tokens_match(a: str, b: str) -> bool:
    """True if two tokens are related: exact, word-boundary-aligned containment,
    or a meaningful common prefix (≥5 chars).

    Containment is restricted to PREFIX/SUFFIX alignment (not arbitrary
    substring) so that short tokens don't match mid-word inside an antonym —
    e.g. 'male' must NOT match 'femalereproductivesystem' (where 'male' sits
    mid-string after 'fe'), but SHOULD match 'malereproductivesystem' (prefix).
    """
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    # Prefix alignment — 'respiratory' in 'respiratorysystem', 'male' in 'male...'
    if len(shorter) >= 3 and longer.startswith(shorter):
        return True
    # Mid-string / suffix containment — 'tract' inside 'gitractregions',
    # 'organs' in 'accessoryorgans'. Require ≥5 chars so short tokens like 'male'
    # can't substring-match antonyms like 'female' (where 'male' sits mid-word).
    if len(shorter) >= 5 and shorter in longer:
        return True
    # Common stem prefix — catches 'digestion' vs 'digestivesystem'
    prefix_len = min(len(a), len(b), 6)
    return prefix_len >= 5 and a[:prefix_len] == b[:prefix_len]


def resolve_sources_for_minor_topics(minor_topic_ids, unit_id):
    """For a list of minor topic IDs, find the notebook source PDFs that contain
    their content. Tries exact filename match first, then falls back to keyword
    overlap (Jaccard ≥ 0.25) for cases where the file was re-uploaded with a
    different name. Strictly unit-scoped.

    Returns (sources, primary_notebook_id, unmatched_topic_ids) where:
      - sources: list of dicts {id, notebook_id, filename, title, extracted_text}
      - primary_notebook_id: the notebook with the most matched sources
      - unmatched_topic_ids: minor topics with no matching PDF in this unit
    """
    if not minor_topic_ids or unit_id is None:
        return [], None, list(minor_topic_ids or [])

    conn = get_conn()
    ph = ",".join("?" * len(minor_topic_ids))
    mt_rows = conn.execute(
        f"SELECT id, name, source_pdf FROM minor_topics WHERE id IN ({ph})",
        list(minor_topic_ids)
    ).fetchall()

    source_pdfs = {r["source_pdf"] for r in mt_rows if r["source_pdf"]}
    if not source_pdfs:
        conn.close()
        return [], None, [r["id"] for r in mt_rows]

    # All notebook sources in this unit (we need them for fuzzy fallback anyway)
    all_src_rows = conn.execute("""
        SELECT ns.id, ns.notebook_id, ns.filename, ns.title, ns.extracted_text
        FROM   notebook_sources ns
        JOIN   notebooks n ON ns.notebook_id = n.id
        WHERE  n.unit_id = ?
          AND  ns.extracted_text IS NOT NULL
    """, [unit_id]).fetchall()
    conn.close()

    all_sources_by_filename = {dict(r)["filename"]: dict(r) for r in all_src_rows}

    matched_sources = {}  # filename → source dict (deduped)

    for wanted_pdf in source_pdfs:
        # 1. Exact match
        if wanted_pdf in all_sources_by_filename:
            matched_sources[wanted_pdf] = all_sources_by_filename[wanted_pdf]
            continue

        # 2. Fuzzy keyword match — substring-aware overlap score.
        # Two tokens match if one is a prefix/substring of the other (handles
        # "respiratory" vs "respiratorysystem", "gastrointestinal" vs "gi", etc.)
        wanted_kw = _filename_keywords(wanted_pdf)
        if not wanted_kw:
            continue

        best_score, best_src = 0.0, None
        for fname, src in all_sources_by_filename.items():
            candidate_kw = _filename_keywords(fname)
            if not candidate_kw:
                continue
            # Score = fraction of wanted keywords that find a soft match in candidate
            matched = sum(
                1 for w in wanted_kw if any(_tokens_match(w, c) for c in candidate_kw)
            )
            score = matched / len(wanted_kw) if wanted_kw else 0
            if score > best_score:
                best_score, best_src = score, src
        if best_score >= 0.40 and best_src:
            matched_sources[wanted_pdf] = best_src

    sources = list(matched_sources.values())
    matched_pdfs = set(matched_sources.keys())
    unmatched_topic_ids = [r["id"] for r in mt_rows
                           if not r["source_pdf"] or r["source_pdf"] not in matched_pdfs]

    nb_counts = {}
    for s in sources:
        nb_counts[s["notebook_id"]] = nb_counts.get(s["notebook_id"], 0) + 1
    primary_notebook_id = max(nb_counts, key=nb_counts.get) if nb_counts else None

    return sources, primary_notebook_id, unmatched_topic_ids
