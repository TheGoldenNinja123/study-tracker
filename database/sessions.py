"""Study sessions, questions, and confidence ratings."""

import json
from datetime import datetime

from .core import get_conn


# ── Sessions & Questions ──────────────────────────────────────────────────────

def create_session(name, source_type, subject_id, topic_id, notebook_id=None):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO quiz_sessions (name, source_type, subject_id, topic_id, notebook_id) VALUES (?, ?, ?, ?, ?)",
        (name, source_type, subject_id, topic_id, notebook_id),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_sessions(unit_id=None):
    conn = get_conn()
    # Sessions are linked to a unit via TWO paths:
    #   - imported sessions: quiz_sessions.subject_id → subjects.unit_id
    #   - notebook sessions: quiz_sessions.notebook_id → notebooks.unit_id
    if unit_id:
        where  = "WHERE (s.unit_id = ? OR nb.unit_id = ?)"
        params = [unit_id, unit_id]
    else:
        where  = ""
        params = []
    rows = conn.execute(f"""
        SELECT qs.*, s.name AS subject_name, t.name AS topic_name,
               (SELECT COUNT(*) FROM questions q WHERE q.session_id = qs.id) AS question_count,
               (SELECT COUNT(*) FROM questions q WHERE q.session_id = qs.id AND q.correct_answer = q.user_answer) AS correct_count
        FROM   quiz_sessions qs
        LEFT   JOIN subjects  s  ON qs.subject_id  = s.id
        LEFT   JOIN topics    t  ON qs.topic_id    = t.id
        LEFT   JOIN notebooks nb ON qs.notebook_id = nb.id
        {where}
        ORDER  BY qs.created_at DESC
    """, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_session(session_id):
    conn = get_conn()
    conn.execute("DELETE FROM quiz_sessions WHERE id = ?", (session_id,))
    conn.commit()
    conn.close()


def create_question(session_id, text, option_a, option_b, option_c, option_d,
                    correct_answer, user_answer, bloom_level, outcome_id,
                    minor_topic_id=None):
    conn = get_conn()
    conn.execute("""
        INSERT INTO questions
            (session_id, text, option_a, option_b, option_c, option_d,
             correct_answer, user_answer, bloom_level, outcome_id, minor_topic_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (session_id, text, option_a, option_b, option_c, option_d,
          correct_answer, user_answer, bloom_level, outcome_id, minor_topic_id))
    conn.commit()
    conn.close()


def get_questions_for_backfill(unit_id=None):
    """Return questions that have an outcome but no minor_topic_id assigned."""
    conn = get_conn()
    if unit_id:
        rows = conn.execute("""
            SELECT q.id, q.text, q.option_a, q.option_b, q.option_c, q.option_d,
                   q.outcome_id
            FROM   questions q
            JOIN   learning_outcomes lo ON q.outcome_id = lo.id
            JOIN   topics   t ON lo.topic_id  = t.id
            JOIN   subjects s ON t.subject_id = s.id
            WHERE  q.outcome_id IS NOT NULL
              AND  q.minor_topic_id IS NULL
              AND  s.unit_id = ?
            ORDER  BY q.outcome_id, q.id
        """, [unit_id]).fetchall()
    else:
        rows = conn.execute("""
            SELECT q.id, q.text, q.option_a, q.option_b, q.option_c, q.option_d,
                   q.outcome_id
            FROM   questions q
            WHERE  q.outcome_id IS NOT NULL
              AND  q.minor_topic_id IS NULL
            ORDER  BY q.outcome_id, q.id
        """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def set_question_minor_topic(question_id, minor_topic_id):
    conn = get_conn()
    conn.execute(
        "UPDATE questions SET minor_topic_id = ? WHERE id = ?",
        (minor_topic_id, question_id),
    )
    conn.commit()
    conn.close()



# ── Confidence Ratings ────────────────────────────────────────────────────────

def save_ratings(ratings):
    conn = get_conn()
    conn.executemany("""
        INSERT INTO confidence_ratings (outcome_id, phase, mechanism, structure)
        VALUES (:outcome_id, :phase, :mechanism, :structure)
    """, ratings)
    conn.commit()
    conn.close()


def get_outcomes_for_rating():
    conn = get_conn()
    rows = conn.execute("""
        SELECT lo.id, lo.name, lo.bloom_level,
               t.name  AS topic_name,
               s.name  AS subject_name,
               COUNT(q.id) AS total_attempts,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_attempts
        FROM   learning_outcomes lo
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.outcome_id = lo.id
        GROUP  BY lo.id
        HAVING total_attempts > 0
        ORDER  BY s.name, t.name, lo.name
    """).fetchall()

    outcome_ids = [r["id"] for r in rows]
    ratings_by_outcome = {}
    if outcome_ids:
        placeholders = ",".join("?" * len(outcome_ids))
        rrows = conn.execute(f"""
            SELECT cr.outcome_id, cr.phase, cr.mechanism, cr.structure, cr.rated_at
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
                "rated_at":  rr["rated_at"],
            }
    conn.close()

    result = []
    for r in rows:
        row = dict(r)
        row["accuracy"] = round(row["correct_attempts"] / row["total_attempts"] * 100, 1)
        r_data = ratings_by_outcome.get(row["id"], {})
        row["before_rating"] = r_data.get("before")
        row["after_rating"]  = r_data.get("after")
        result.append(row)
    return result


def get_rating_status():
    conn = get_conn()
    today = datetime.now().date().isoformat()
    rows = conn.execute("""
        SELECT DISTINCT phase
        FROM confidence_ratings
        WHERE date(rated_at) = ?
    """, (today,)).fetchall()
    conn.close()
    phases = [r["phase"] for r in rows]
    suggested = "after" if "before" in phases else "before"
    return {"today_phases": phases, "suggested_phase": suggested}

