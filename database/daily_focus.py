"""Daily focus checklist and app activity calendar."""

import json
from datetime import datetime

from .core import get_conn


# ── Daily Focus ───────────────────────────────────────────────────────────────

def get_daily_focus(focus_date: str, unit_id=None):
    """Return today's committed focus topics, optionally filtered by unit."""
    conn = get_conn()
    where  = "AND df.unit_id = ?" if unit_id else ""
    params = [focus_date, unit_id] if unit_id else [focus_date]
    rows = conn.execute(f"""
        SELECT df.id, df.unit_id, df.minor_topic_id, df.focus_date,
               df.checked_off, df.checked_at,
               mt.name        AS topic_name,
               lo.name        AS outcome_name,
               lo.bloom_level,
               t.name         AS topic_area,
               s.name         AS subject_name,
               u.name         AS unit_name,
               u.planner_key  AS unit_key,
               COUNT(DISTINCT q.id) AS question_count,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_count
        FROM   daily_focus df
        JOIN   minor_topics mt ON df.minor_topic_id = mt.id
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t  ON lo.topic_id  = t.id
        JOIN   subjects s  ON t.subject_id = s.id
        JOIN   units    u  ON df.unit_id   = u.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  df.focus_date = ? {where}
        GROUP  BY df.id
        ORDER  BY df.unit_id, df.id
    """, params).fetchall()
    conn.close()
    result = []
    for r in rows:
        row = dict(r)
        qc = row["question_count"] or 0
        cc = row["correct_count"] or 0
        row["accuracy"] = round(cc / qc * 100, 1) if qc else None
        result.append(row)
    return result


def has_daily_focus(focus_date: str, unit_id: int) -> bool:
    conn = get_conn()
    count = conn.execute(
        "SELECT COUNT(*) FROM daily_focus WHERE focus_date = ? AND unit_id = ?",
        (focus_date, unit_id)
    ).fetchone()[0]
    conn.close()
    return count > 0


def set_daily_focus(focus_date: str, unit_id: int, minor_topic_ids: list):
    """Replace today's focus topics for a unit (max 3). Preserves check-off state for kept topics."""
    conn = get_conn()
    # Keep existing checked-off states for minor_topic_ids that were already committed
    existing = conn.execute(
        "SELECT minor_topic_id, checked_off, checked_at FROM daily_focus WHERE focus_date = ? AND unit_id = ?",
        (focus_date, unit_id)
    ).fetchall()
    existing_state = {r["minor_topic_id"]: r for r in existing}

    conn.execute("DELETE FROM daily_focus WHERE focus_date = ? AND unit_id = ?", (focus_date, unit_id))
    for mt_id in minor_topic_ids[:3]:
        prev = existing_state.get(mt_id)
        checked_off = prev["checked_off"] if prev else 0
        checked_at  = prev["checked_at"]  if prev else None
        conn.execute(
            "INSERT INTO daily_focus (unit_id, minor_topic_id, focus_date, checked_off, checked_at) VALUES (?, ?, ?, ?, ?)",
            (unit_id, mt_id, focus_date, checked_off, checked_at)
        )
    conn.commit()
    conn.close()


def check_daily_focus(focus_date: str, unit_id: int, minor_topic_id: int, checked: bool):
    from datetime import datetime
    conn = get_conn()
    now = datetime.now().isoformat(timespec="seconds") if checked else None
    conn.execute(
        "UPDATE daily_focus SET checked_off = ?, checked_at = ? WHERE focus_date = ? AND unit_id = ? AND minor_topic_id = ?",
        (1 if checked else 0, now, focus_date, unit_id, minor_topic_id)
    )
    conn.commit()
    conn.close()


# ── App Activity / Calendar ──────────────────────────────────────────────────

def record_activity(seconds: int, day: str = None):
    """Add `seconds` of app time to the given local day (defaults to today)."""
    if seconds <= 0:
        return
    if day is None:
        day = datetime.now().date().isoformat()
    conn = get_conn()
    conn.execute("""
        INSERT INTO app_activity (activity_date, seconds_spent, updated_at)
        VALUES (?, ?, datetime('now', 'localtime'))
        ON CONFLICT(activity_date) DO UPDATE SET
            seconds_spent = seconds_spent + excluded.seconds_spent,
            updated_at    = excluded.updated_at
    """, (day, seconds))
    conn.commit()
    conn.close()


def get_activity_calendar(start_date: str, end_date: str) -> dict:
    """Return {YYYY-MM-DD: {questions, seconds}} for the inclusive date range."""
    conn = get_conn()
    q_rows = conn.execute("""
        SELECT date(created_at) AS day, COUNT(*) AS questions
        FROM   questions
        WHERE  date(created_at) BETWEEN ? AND ?
        GROUP  BY day
    """, (start_date, end_date)).fetchall()
    a_rows = conn.execute("""
        SELECT activity_date AS day, seconds_spent
        FROM   app_activity
        WHERE  activity_date BETWEEN ? AND ?
    """, (start_date, end_date)).fetchall()
    conn.close()

    days = {}
    for r in q_rows:
        days.setdefault(r["day"], {})["questions"] = r["questions"]
    for r in a_rows:
        days.setdefault(r["day"], {})["seconds"] = r["seconds_spent"]
    return {
        day: {"questions": d.get("questions", 0), "seconds": d.get("seconds", 0)}
        for day, d in days.items()
    }


def get_activity_summary() -> dict:
    """All-time totals plus the current consecutive-day study streak."""
    from datetime import timedelta
    conn = get_conn()
    total_q   = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    total_sec = conn.execute("SELECT COALESCE(SUM(seconds_spent), 0) FROM app_activity").fetchone()[0]
    q_days = conn.execute("SELECT DISTINCT date(created_at) AS d FROM questions").fetchall()
    a_days = conn.execute("SELECT DISTINCT activity_date AS d FROM app_activity").fetchall()
    conn.close()

    active = {r["d"] for r in q_days if r["d"]} | {r["d"] for r in a_days if r["d"]}

    # Streak = consecutive days with activity ending today (or yesterday if nothing yet today)
    streak = 0
    cur = datetime.now().date()
    if cur.isoformat() not in active:
        cur = cur - timedelta(days=1)
    while cur.isoformat() in active:
        streak += 1
        cur = cur - timedelta(days=1)

    return {
        "total_questions": total_q,
        "total_seconds":   total_sec,
        "active_days":     len(active),
        "streak":          streak,
    }

