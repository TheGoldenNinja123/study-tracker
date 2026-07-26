"""Units, subjects, topics, and learning-outcome CRUD."""

import json
import sqlite3

from .core import get_conn


# ── Units ─────────────────────────────────────────────────────────────────────

def get_units():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM units ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_unit(name, planner_key=None, exam_date=None):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO units (name, planner_key, exam_date) VALUES (?, ?, ?)",
        (name, planner_key, exam_date or None)
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def update_unit(unit_id, name, planner_key=None, exam_date=None):
    conn = get_conn()
    conn.execute(
        "UPDATE units SET name = ?, planner_key = ?, exam_date = ? WHERE id = ?",
        (name, planner_key, exam_date or None, unit_id)
    )
    conn.commit()
    conn.close()


def delete_unit(unit_id):
    conn = get_conn()
    conn.execute("UPDATE subjects  SET unit_id = NULL WHERE unit_id = ?", (unit_id,))
    conn.execute("UPDATE notebooks SET unit_id = NULL WHERE unit_id = ?", (unit_id,))
    conn.execute("DELETE FROM units WHERE id = ?", (unit_id,))
    conn.commit()
    conn.close()


# ── Subjects ──────────────────────────────────────────────────────────────────

def create_subject(name, unit_id=None):
    conn = get_conn()
    cur = conn.execute("INSERT INTO subjects (name, unit_id) VALUES (?, ?)", (name, unit_id))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_subjects(unit_id=None):
    conn = get_conn()
    if unit_id:
        rows = conn.execute(
            "SELECT * FROM subjects WHERE unit_id = ? ORDER BY name", (unit_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM subjects ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_subject(subject_id, name):
    conn = get_conn()
    conn.execute("UPDATE subjects SET name = ? WHERE id = ?", (name, subject_id))
    conn.commit()
    conn.close()

def _cascade_delete_outcomes(conn, outcome_ids):
    """Null FKs then delete minor_topics and learning_outcomes for given outcome IDs."""
    if not outcome_ids:
        return
    placeholders = ",".join("?" * len(outcome_ids))
    conn.execute(
        f"UPDATE questions SET outcome_id = NULL WHERE outcome_id IN ({placeholders})",
        outcome_ids
    )
    minor_ids = [r[0] for r in conn.execute(
        f"SELECT id FROM minor_topics WHERE outcome_id IN ({placeholders})", outcome_ids
    ).fetchall()]
    if minor_ids:
        mp = ",".join("?" * len(minor_ids))
        conn.execute(f"UPDATE questions SET minor_topic_id = NULL WHERE minor_topic_id IN ({mp})", minor_ids)
        conn.execute(f"DELETE FROM minor_topics WHERE id IN ({mp})", minor_ids)
    conn.execute(f"DELETE FROM learning_outcomes WHERE id IN ({placeholders})", outcome_ids)


def delete_subject(subject_id):
    conn = get_conn()
    topic_ids = [r[0] for r in conn.execute(
        "SELECT id FROM topics WHERE subject_id = ?", (subject_id,)
    ).fetchall()]
    outcome_ids = []
    for tid in topic_ids:
        outcome_ids += [r[0] for r in conn.execute(
            "SELECT id FROM learning_outcomes WHERE topic_id = ?", (tid,)
        ).fetchall()]
    conn.execute("UPDATE quiz_sessions SET subject_id = NULL WHERE subject_id = ?", (subject_id,))
    if topic_ids:
        tp = ",".join("?" * len(topic_ids))
        conn.execute(f"UPDATE quiz_sessions SET topic_id = NULL WHERE topic_id IN ({tp})", topic_ids)
    _cascade_delete_outcomes(conn, outcome_ids)
    if topic_ids:
        tp = ",".join("?" * len(topic_ids))
        conn.execute(f"DELETE FROM topics WHERE id IN ({tp})", topic_ids)
    conn.execute("DELETE FROM subjects WHERE id = ?", (subject_id,))
    conn.commit()
    conn.close()


# ── Topics ────────────────────────────────────────────────────────────────────

def create_topic(name, subject_id):
    conn = get_conn()
    cur = conn.execute("INSERT INTO topics (name, subject_id) VALUES (?, ?)", (name, subject_id))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_topics(subject_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM topics WHERE subject_id = ? ORDER BY name", (subject_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_topic(topic_id, name):
    conn = get_conn()
    conn.execute("UPDATE topics SET name = ? WHERE id = ?", (name, topic_id))
    conn.commit()
    conn.close()

def delete_topic(topic_id):
    conn = get_conn()
    outcome_ids = [r[0] for r in conn.execute(
        "SELECT id FROM learning_outcomes WHERE topic_id = ?", (topic_id,)
    ).fetchall()]
    conn.execute("UPDATE quiz_sessions SET topic_id = NULL WHERE topic_id = ?", (topic_id,))
    _cascade_delete_outcomes(conn, outcome_ids)
    conn.execute("DELETE FROM topics WHERE id = ?", (topic_id,))
    conn.commit()
    conn.close()


# ── Learning Outcomes ─────────────────────────────────────────────────────────

def create_outcome(name, topic_id, bloom_level):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO learning_outcomes (name, topic_id, bloom_level) VALUES (?, ?, ?)",
        (name, topic_id, bloom_level),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_outcomes(topic_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM learning_outcomes WHERE topic_id = ? ORDER BY name", (topic_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_outcomes():
    conn = get_conn()
    rows = conn.execute("""
        SELECT lo.*, t.name AS topic_name, s.name AS subject_name, s.id AS subject_id
        FROM   learning_outcomes lo
        JOIN   topics t  ON lo.topic_id   = t.id
        JOIN   subjects s ON t.subject_id = s.id
        ORDER  BY s.name, t.name, lo.name
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]



def update_outcome(outcome_id, name):
    conn = get_conn()
    conn.execute("UPDATE learning_outcomes SET name = ? WHERE id = ?", (name, outcome_id))
    conn.commit()
    conn.close()

def delete_outcome(outcome_id):
    conn = get_conn()
    _cascade_delete_outcomes(conn, [outcome_id])
    conn.commit()
    conn.close()

