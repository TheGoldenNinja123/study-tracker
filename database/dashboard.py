"""Dashboard queries: bloom breakdown, review queue, outcome mapping,
minor-topic progress, focus planner, and focused brief data."""

import json
from datetime import datetime

from .core import get_conn, _build_filter
from .minor_topics import _fetch_minor_topics_for_outcomes


# ── Dashboard: Bloom's Breakdown ──────────────────────────────────────────────

def get_bloom_breakdown(subject_id=None, topic_id=None, unit_id=None):
    conn = get_conn()
    # A question reaches a topic/subject by EITHER path:
    #   direct:      q.outcome_id      → lo  → t  → s   (study-session quizzes)
    #   minor-topic: q.minor_topic_id  → lo2 → t2 → s2  (notebook quizzes)
    # Notebook questions have outcome_id = NULL, so a subject/topic filter that
    # only checks the direct path returns NOTHING. Match against both paths.
    if topic_id:
        where  = "WHERE (lo.topic_id = ? OR lo2.topic_id = ?)"
        params = [topic_id, topic_id]
    elif subject_id:
        where  = "WHERE (t.subject_id = ? OR t2.subject_id = ?)"
        params = [subject_id, subject_id]
    elif unit_id:
        # Unit reachable via either subject path or the session's notebook.
        where  = "WHERE (s.unit_id = ? OR s2.unit_id = ? OR nb.unit_id = ?)"
        params = [unit_id, unit_id, unit_id]
    else:
        where  = ""
        params = []
    rows = conn.execute(f"""
        SELECT q.bloom_level,
               COUNT(*)  AS total,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct
        FROM   questions q
        JOIN   quiz_sessions          qs  ON q.session_id     = qs.id
        LEFT   JOIN learning_outcomes lo  ON q.outcome_id     = lo.id
        LEFT   JOIN topics             t  ON lo.topic_id      = t.id
        LEFT   JOIN subjects           s  ON t.subject_id     = s.id
        LEFT   JOIN minor_topics      mt  ON q.minor_topic_id = mt.id
        LEFT   JOIN learning_outcomes lo2 ON mt.outcome_id    = lo2.id
        LEFT   JOIN topics            t2  ON lo2.topic_id     = t2.id
        LEFT   JOIN subjects          s2  ON t2.subject_id    = s2.id
        LEFT   JOIN notebooks         nb  ON qs.notebook_id   = nb.id
        {where}
        GROUP  BY q.bloom_level
    """, params).fetchall()
    conn.close()

    result = {}
    for r in rows:
        total = r["total"]
        correct = r["correct"]
        result[r["bloom_level"]] = {
            "total":    total,
            "correct":  correct,
            "incorrect": total - correct,
            "accuracy": round(correct / total * 100, 1) if total else 0,
        }
    return result


# ── Dashboard: Due for Review ─────────────────────────────────────────────────

def get_due_for_review(unit_id=None):
    conn = get_conn()
    unit_filter = "AND s.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    # Use correlated subqueries to avoid cross-product and include both direct and
    # minor-topic questions, consistent with get_focus_planner_data accuracy.
    rows = conn.execute(f"""
        SELECT lo.id,
               lo.name,
               lo.bloom_level,
               t.name  AS topic_name,
               s.name  AS subject_name,
               (SELECT COUNT(DISTINCT q.id)
                FROM questions q WHERE q.outcome_id = lo.id) AS direct_count,
               (SELECT COALESCE(SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END), 0)
                FROM questions q WHERE q.outcome_id = lo.id) AS direct_correct,
               (SELECT COUNT(DISTINCT q.id)
                FROM minor_topics mt2
                JOIN questions q ON q.minor_topic_id = mt2.id AND q.outcome_id IS NULL
                WHERE mt2.outcome_id = lo.id) AS mt_count,
               (SELECT COALESCE(SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END), 0)
                FROM minor_topics mt2
                JOIN questions q ON q.minor_topic_id = mt2.id AND q.outcome_id IS NULL
                WHERE mt2.outcome_id = lo.id) AS mt_correct,
               (SELECT MAX(q.created_at) FROM questions q WHERE q.outcome_id = lo.id) AS direct_last,
               (SELECT MAX(q.created_at)
                FROM minor_topics mt2
                JOIN questions q ON q.minor_topic_id = mt2.id AND q.outcome_id IS NULL
                WHERE mt2.outcome_id = lo.id) AS mt_last
        FROM   learning_outcomes lo
        JOIN   topics   t ON lo.topic_id   = t.id
        JOIN   subjects s ON t.subject_id  = s.id
        WHERE  1=1 {unit_filter}
    """, params).fetchall()
    conn.close()

    now = datetime.now()
    due = []
    for r in rows:
        row = dict(r)
        total   = (row["direct_count"]   or 0) + (row["mt_count"]   or 0)
        correct = (row["direct_correct"] or 0) + (row["mt_correct"] or 0)
        if total == 0:
            continue

        acc = correct / total

        # Most recent attempt across direct and minor-topic questions
        d_last = row["direct_last"]
        m_last = row["mt_last"]
        if d_last and m_last:
            last_str = d_last if d_last > m_last else m_last
        else:
            last_str = d_last or m_last
        if not last_str:
            continue
        last = datetime.fromisoformat(last_str)
        days_since = (now - last).days

        if acc < 0.50:
            interval = 1
        elif acc < 0.70:
            interval = 3
        elif acc < 0.85:
            interval = 7
        else:
            interval = 14

        if days_since >= interval:
            row["days_since"]      = days_since
            row["accuracy"]        = round(acc * 100, 1)
            row["total_attempts"]  = total
            row["review_interval"] = interval
            row["urgency"] = (
                "high"   if days_since >= interval * 2 else
                "medium" if days_since >= interval     else
                "low"
            )
            due.append(row)

    return sorted(due, key=lambda x: (-{"high": 2, "medium": 1, "low": 0}[x["urgency"]], x["days_since"]), reverse=False)


# ── Dashboard: Outcome Mapping ────────────────────────────────────────────────

def get_outcome_mapping(subject_id=None, topic_id=None, unit_id=None):
    conn = get_conn()
    where, params = _build_filter(subject_id, topic_id, unit_id)
    rows = conn.execute(f"""
        SELECT lo.id   AS outcome_id,
               lo.name AS outcome_name,
               lo.bloom_level,
               t.name  AS topic_name,
               s.name  AS subject_name,
               -- Direct questions (outcome_id on question)
               COUNT(DISTINCT q_direct.id) AS direct_count,
               SUM(CASE WHEN q_direct.correct_answer = q_direct.user_answer THEN 1 ELSE 0 END) AS direct_correct,
               -- Notebook questions linked via minor topics
               COUNT(DISTINCT q_mt.id) AS mt_count,
               SUM(CASE WHEN q_mt.correct_answer = q_mt.user_answer THEN 1 ELSE 0 END) AS mt_correct
        FROM   learning_outcomes lo
        JOIN   topics   t  ON lo.topic_id  = t.id
        JOIN   subjects s  ON t.subject_id = s.id
        LEFT   JOIN questions q_direct ON q_direct.outcome_id = lo.id
        LEFT   JOIN minor_topics mt ON mt.outcome_id = lo.id
        LEFT   JOIN questions q_mt  ON q_mt.minor_topic_id = mt.id
                                    AND q_mt.outcome_id IS NULL
        {where}
        GROUP  BY lo.id
        ORDER  BY s.name, t.name, lo.name
    """, params).fetchall()

    outcome_ids = [r["outcome_id"] for r in rows]
    questions_by_outcome = {}
    ratings_by_outcome   = {}
    if outcome_ids:
        placeholders = ",".join("?" * len(outcome_ids))
        qrows = conn.execute(f"""
            SELECT q.outcome_id, q.text, q.correct_answer, q.user_answer, q.bloom_level
            FROM   questions q
            WHERE  q.outcome_id IN ({placeholders})
            ORDER  BY q.created_at DESC
        """, outcome_ids).fetchall()
        for qr in qrows:
            oid = qr["outcome_id"]
            questions_by_outcome.setdefault(oid, []).append({
                "text":           qr["text"],
                "correct_answer": qr["correct_answer"],
                "user_answer":    qr["user_answer"],
                "correct":        qr["correct_answer"] == qr["user_answer"],
                "bloom_level":    qr["bloom_level"],
            })

        rrows = conn.execute(f"""
            SELECT cr.outcome_id, cr.phase, cr.mechanism, cr.structure
            FROM   confidence_ratings cr
            JOIN (
                SELECT outcome_id, phase, MAX(id) AS max_id
                FROM   confidence_ratings
                WHERE  outcome_id IN ({placeholders})
                GROUP  BY outcome_id, phase
            ) latest ON cr.id = latest.max_id
        """, outcome_ids).fetchall()
        for rr in rrows:
            oid = rr["outcome_id"]
            ratings_by_outcome.setdefault(oid, {})[rr["phase"]] = {
                "mechanism": rr["mechanism"],
                "structure": rr["structure"],
            }

    minor_topics_by_outcome = _fetch_minor_topics_for_outcomes(conn, outcome_ids)
    conn.close()

    result = []
    for r in rows:
        row = dict(r)
        # Combine direct questions (outcome_id) with notebook questions (via minor topics)
        direct_qc = row["direct_count"] or 0
        direct_cc = row["direct_correct"] or 0
        mt_qc     = row["mt_count"] or 0
        mt_cc     = row["mt_correct"] or 0
        qc = direct_qc + mt_qc
        cc = direct_cc + mt_cc
        row["question_count"]  = qc
        row["correct_count"]   = cc
        row["notebook_count"]  = mt_qc   # how many came from notebook quizzes
        row["accuracy"]        = round(cc / qc * 100, 1) if qc else None
        row["questions"]       = questions_by_outcome.get(row["outcome_id"], [])
        row["minor_topics"]    = minor_topics_by_outcome.get(row["outcome_id"], [])

        r_data = ratings_by_outcome.get(row["outcome_id"], {})
        row["before_rating"] = r_data.get("before")
        row["after_rating"]  = r_data.get("after")
        if row["before_rating"] and row["after_rating"]:
            row["confidence_delta"] = {
                "mechanism": row["after_rating"]["mechanism"] - row["before_rating"]["mechanism"],
                "structure": row["after_rating"]["structure"] - row["before_rating"]["structure"],
            }
        else:
            row["confidence_delta"] = None
        result.append(row)
    return result



# ── Dashboard: Minor Topic Progress ──────────────────────────────────────────

def get_minor_topic_progress(unit_id=None):
    conn = get_conn()
    where  = "WHERE s.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    rows = conn.execute(f"""
        SELECT
            mt.id, mt.name, mt.outcome_id,
            lo.name  AS outcome_name,
            lo.topic_id,
            t.name   AS topic_name,
            s.name   AS subject_name,
            COUNT(DISTINCT q.id) AS question_count,
            SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_count,
            (SELECT mechanism FROM minor_topic_ratings
             WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_mechanism,
            (SELECT structure  FROM minor_topic_ratings
             WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_structure,
            (SELECT phase      FROM minor_topic_ratings
             WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_phase
        FROM   minor_topics mt
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        {where}
        GROUP  BY mt.id
        ORDER  BY s.name, t.name, lo.name, mt.name
    """, params).fetchall()
    conn.close()

    all_topics = []
    for r in rows:
        mt = dict(r)
        mt["covered"]       = mt["question_count"] > 0
        mt["correct_count"] = mt["correct_count"] or 0
        mt["accuracy"]      = (
            round(mt["correct_count"] / mt["question_count"] * 100, 1)
            if mt["question_count"] else None
        )
        mt["rated"]   = mt["latest_mechanism"] is not None
        if mt["rated"]:
            mt["avg_confidence"] = round(
                (mt["latest_mechanism"] + mt["latest_structure"]) / 2, 1
            )
        else:
            mt["avg_confidence"] = None
        all_topics.append(mt)

    total   = len(all_topics)
    covered = sum(1 for m in all_topics if m["covered"])
    rated   = sum(1 for m in all_topics if m["rated"])

    # Confidence distribution: bucket avg into 1–5
    conf_dist = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    for m in all_topics:
        if m["avg_confidence"] is not None:
            bucket = min(5, max(1, round(m["avg_confidence"])))
            conf_dist[bucket] += 1

    # Gaps: not covered AND not rated (highest priority blind spots)
    gaps = [m for m in all_topics if not m["covered"] and not m["rated"]][:12]

    # Weak: rated with avg confidence < 3
    weak = sorted(
        [m for m in all_topics if m["avg_confidence"] is not None and m["avg_confidence"] < 3],
        key=lambda x: x["avg_confidence"],
    )[:12]

    # Group by topic for accordion
    seen_groups = {}  # topic_id -> group dict
    by_topic = []
    for m in all_topics:
        key = m["topic_id"]
        if key not in seen_groups:
            group = {
                "topic_id":    m["topic_id"],
                "topic_name":  m["topic_name"],
                "subject_name": m["subject_name"],
                "minor_topics": [],
            }
            seen_groups[key] = group
            by_topic.append(group)
        seen_groups[key]["minor_topics"].append(m)

    return {
        "summary": {
            "total":        total,
            "covered":      covered,
            "uncovered":    total - covered,
            "coverage_pct": round(covered / total * 100, 1) if total else 0,
            "rated":        rated,
            "unrated":      total - rated,
            "rating_pct":   round(rated  / total * 100, 1) if total else 0,
        },
        "conf_dist":  conf_dist,
        "gaps":       gaps,
        "weak":       weak,
        "by_topic":   by_topic,
    }


# ── Focus Planner ─────────────────────────────────────────────────────────────

def get_focus_planner_data(unit_id=None):
    """Return all outcomes and minor topics with quiz + confidence stats for weakness analysis."""
    conn = get_conn()
    unit_filter = "AND s.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []

    outcome_rows = conn.execute(f"""
        SELECT
            lo.id,
            lo.name,
            lo.topic_id,
            lo.bloom_level,
            t.name   AS topic_name,
            s.name   AS subject_name,
            -- Direct questions via correlated subquery (avoids cross-product with minor_topics)
            (SELECT COUNT(DISTINCT q.id)
             FROM questions q WHERE q.outcome_id = lo.id) AS direct_count,
            (SELECT COALESCE(SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END), 0)
             FROM questions q WHERE q.outcome_id = lo.id) AS direct_correct,
            -- Notebook questions via minor topics (outcome_id IS NULL)
            (SELECT COUNT(DISTINCT q.id)
             FROM minor_topics mt2
             JOIN questions q ON q.minor_topic_id = mt2.id AND q.outcome_id IS NULL
             WHERE mt2.outcome_id = lo.id) AS mt_count,
            (SELECT COALESCE(SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END), 0)
             FROM minor_topics mt2
             JOIN questions q ON q.minor_topic_id = mt2.id AND q.outcome_id IS NULL
             WHERE mt2.outcome_id = lo.id) AS mt_correct,
            (SELECT mechanism FROM confidence_ratings
             WHERE outcome_id = lo.id AND phase = 'after'
             ORDER BY id DESC LIMIT 1) AS conf_mech,
            (SELECT structure FROM confidence_ratings
             WHERE outcome_id = lo.id AND phase = 'after'
             ORDER BY id DESC LIMIT 1) AS conf_struct
        FROM   learning_outcomes lo
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        WHERE  1=1 {unit_filter}
        ORDER  BY s.name, t.name, lo.name
    """, params).fetchall()

    # Build sibling map: each (name, topic_id) group shares minor topics
    sibling_groups = {}   # (name, topic_id) -> [outcome_ids]
    for r in outcome_rows:
        key = (r["name"], r["topic_id"])
        sibling_groups.setdefault(key, []).append(r["id"])

    mt_rows = conn.execute("""
        SELECT
            mt.id,
            mt.name,
            mt.outcome_id,
            COUNT(DISTINCT q.id) AS question_count,
            SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_count,
            SUM(CASE WHEN q.bloom_level = 'recall'      THEN 1 ELSE 0 END) AS recall_total,
            SUM(CASE WHEN q.bloom_level = 'recall'      AND q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS recall_correct,
            SUM(CASE WHEN q.bloom_level = 'application' THEN 1 ELSE 0 END) AS app_total,
            SUM(CASE WHEN q.bloom_level = 'application' AND q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS app_correct,
            SUM(CASE WHEN q.bloom_level = 'integration' THEN 1 ELSE 0 END) AS analysis_total,
            SUM(CASE WHEN q.bloom_level = 'integration' AND q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS analysis_correct
        FROM   minor_topics mt
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        GROUP  BY mt.id
    """).fetchall()

    conn.close()

    # Map outcome_id -> (name, topic_id) key for sibling lookup
    outcome_to_key = {r["id"]: (r["name"], r["topic_id"]) for r in outcome_rows}

    # Index minor topics by ALL sibling outcome IDs so each bloom variant gets them
    mt_by_outcome = {}
    seen_per_group = {}  # sibling_key -> set of mt ids already added (dedup)
    for r in mt_rows:
        mt = dict(r)
        mt["correct_count"] = mt["correct_count"] or 0
        mt["accuracy"] = (
            round(mt["correct_count"] / mt["question_count"] * 100, 1)
            if mt["question_count"] else None
        )
        mt["bloom_stats"] = {
            "recall":      {"total": mt["recall_total"] or 0,   "correct": mt["recall_correct"] or 0},
            "application": {"total": mt["app_total"] or 0,      "correct": mt["app_correct"] or 0},
            "integration": {"total": mt["analysis_total"] or 0, "correct": mt["analysis_correct"] or 0},
        }
        key = outcome_to_key.get(mt["outcome_id"])
        if key is None:
            mt_by_outcome.setdefault(mt["outcome_id"], []).append(mt)
            continue
        seen = seen_per_group.setdefault(key, set())
        if mt["id"] in seen:
            continue
        seen.add(mt["id"])
        for sib_id in sibling_groups.get(key, [mt["outcome_id"]]):
            mt_by_outcome.setdefault(sib_id, []).append(mt)

    outcomes = []
    for r in outcome_rows:
        o = dict(r)
        # Combine direct questions and notebook questions (via minor topics)
        direct_qc = o["direct_count"] or 0
        direct_cc = o["direct_correct"] or 0
        mt_qc     = o["mt_count"] or 0
        mt_cc     = o["mt_correct"] or 0
        qc = direct_qc + mt_qc
        cc = direct_cc + mt_cc
        o["question_count"] = qc
        o["correct_count"]  = cc
        o["accuracy"] = round(cc / qc * 100, 1) if qc else None
        o["avg_conf"] = (
            round((o["conf_mech"] + o["conf_struct"]) / 2, 1)
            if o["conf_mech"] is not None else None
        )
        o["minor_topics"] = mt_by_outcome.get(o["id"], [])

        quiz_weak = o["accuracy"] is not None and o["accuracy"] < 65
        conf_weak = o["avg_conf"]  is not None and o["avg_conf"]  < 3

        # Use sibling minor topics (already fetched into o["minor_topics"]) to determine
        # if the topic is truly untested — avoids false "untested" when questions exist
        # on a sibling bloom-level outcome's minor topics
        sibling_total_q = sum(mt["question_count"] for mt in o["minor_topics"])
        truly_untested = qc == 0 and sibling_total_q == 0 and o["avg_conf"] is None

        if quiz_weak and conf_weak:
            o["priority"] = "critical"
        elif quiz_weak:
            o["priority"] = "quiz"
        elif conf_weak:
            o["priority"] = "confidence"
        elif truly_untested:
            o["priority"] = "untested"
        else:
            o["priority"] = None

        outcomes.append(o)

    return outcomes


# ── Focused Brief ─────────────────────────────────────────────────────────────

def get_focused_brief_data(minor_topic_ids):
    """Return data needed to build a focused brief for specific minor topic IDs."""
    if not minor_topic_ids:
        return []
    conn = get_conn()
    ph = ",".join("?" * len(minor_topic_ids))
    rows = conn.execute(f"""
        SELECT
            mt.id, mt.name,
            lo.id AS outcome_id, lo.name AS outcome_name, lo.bloom_level,
            t.name  AS topic_name,
            s.name  AS subject_name,
            COUNT(DISTINCT q.id) AS question_count,
            COALESCE(SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END), 0) AS correct_count,
            (SELECT mechanism FROM minor_topic_ratings
             WHERE minor_topic_id = mt.id AND phase = 'before'
             ORDER BY id DESC LIMIT 1) AS before_mech,
            (SELECT structure  FROM minor_topic_ratings
             WHERE minor_topic_id = mt.id AND phase = 'before'
             ORDER BY id DESC LIMIT 1) AS before_struct
        FROM   minor_topics mt
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  mt.id IN ({ph})
        GROUP  BY mt.id
    """, minor_topic_ids).fetchall()
    conn.close()
    result = []
    for r in rows:
        row = dict(r)
        row["accuracy"] = (
            round(row["correct_count"] / row["question_count"] * 100, 1)
            if row["question_count"] else None
        )
        result.append(row)
    by_id = {r["id"]: r for r in result}
    return [by_id[i] for i in minor_topic_ids if i in by_id]

