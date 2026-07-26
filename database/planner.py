"""Planner reflections and per-day quiz accuracy."""

import json

from .core import get_conn


def save_planner_reflection(date, energy, confusion, incomplete, what_clicked=None, tomorrow_focus=None):
    import json
    conn = get_conn()
    conn.execute("""
        INSERT INTO planner_reflections (date, energy, confusion, incomplete_json, what_clicked, tomorrow_focus)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(date) DO UPDATE SET
            energy          = excluded.energy,
            confusion       = excluded.confusion,
            incomplete_json = excluded.incomplete_json,
            what_clicked    = excluded.what_clicked,
            tomorrow_focus  = excluded.tomorrow_focus
    """, (date, energy, confusion, json.dumps(incomplete or []), what_clicked, tomorrow_focus))
    conn.commit()
    conn.close()


def save_planner_topic_confidence(date, confidences):
    conn = get_conn()
    for entry in confidences:
        conn.execute("""
            INSERT INTO planner_topic_confidence (date, topic, unit, mechanism, structure)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date, topic, unit) DO UPDATE SET
                mechanism = excluded.mechanism,
                structure = excluded.structure
        """, (date, entry["topic"], entry["unit"],
              entry.get("mechanism"), entry.get("structure")))
    conn.commit()
    conn.close()


def get_planner_reflection(date):
    import json
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM planner_reflections WHERE date = ?", (date,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    result = dict(row)
    result["incomplete"] = json.loads(result.pop("incomplete_json") or "[]")
    result.pop("id", None)
    result.pop("created_at", None)
    return result


def get_today_quiz_accuracy(date):
    """Return a list of {name, source_type, total, correct, accuracy} for all sessions created today."""
    conn = get_conn()
    sessions = conn.execute(
        "SELECT id, name, source_type FROM quiz_sessions WHERE date(created_at) = ?", (date,)
    ).fetchall()
    rows = []
    for s in sessions:
        r = conn.execute(
            "SELECT COUNT(*) as total, SUM(CASE WHEN user_answer = correct_answer THEN 1 ELSE 0 END) as correct FROM questions WHERE session_id = ?",
            (s["id"],)
        ).fetchone()
        total   = r["total"] or 0
        correct = r["correct"] or 0
        rows.append({
            "name":        s["name"],
            "source_type": s["source_type"],
            "total":       total,
            "correct":     correct,
            "accuracy":    round(correct / total * 100) if total else None,
        })
    conn.close()
    return rows

