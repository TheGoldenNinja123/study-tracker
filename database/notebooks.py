"""Notebooks and their PDF sources."""

import json

from datetime import date

from .core import get_conn


# ── Notebooks ─────────────────────────────────────────────────────────────────

def get_notebooks(unit_id=None):
    conn = get_conn()
    where  = "WHERE n.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    rows = conn.execute(f"""
        SELECT n.id, n.name, n.description, n.created_at, n.unit_id,
               COUNT(ns.id) AS source_count
        FROM   notebooks n
        LEFT   JOIN notebook_sources ns ON ns.notebook_id = n.id
        {where}
        GROUP  BY n.id
        ORDER  BY n.created_at DESC
    """, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_notebook(name, description, unit_id=None):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO notebooks (name, description, unit_id) VALUES (?, ?, ?)",
        (name, description, unit_id),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def delete_notebook(notebook_id):
    conn = get_conn()
    conn.execute("DELETE FROM notebooks WHERE id = ?", (notebook_id,))
    conn.commit()
    conn.close()


def get_notebook_sources(notebook_id):
    conn = get_conn()
    rows = conn.execute("""
        SELECT id, task_id, filename, unit, title,
               (extracted_text IS NOT NULL) AS has_text,
               extracted_at, created_at
        FROM   notebook_sources
        WHERE  notebook_id = ?
        ORDER  BY created_at ASC
    """, (notebook_id,)).fetchall()
    # Topic tags per source (id + name), so the UI can show/edit them.
    tag_rows = conn.execute("""
        SELECT nst.source_id, t.id AS topic_id, t.name AS topic_name
        FROM   notebook_source_topics nst
        JOIN   topics t ON nst.topic_id = t.id
        JOIN   notebook_sources ns ON nst.source_id = ns.id
        WHERE  ns.notebook_id = ?
    """, (notebook_id,)).fetchall()
    conn.close()
    tags_by_source = {}
    for tr in tag_rows:
        tags_by_source.setdefault(tr["source_id"], []).append(
            {"id": tr["topic_id"], "name": tr["topic_name"]}
        )
    result = []
    for r in rows:
        d = dict(r)
        d["has_text"] = bool(d["has_text"])
        d["topics"] = tags_by_source.get(d["id"], [])
        result.append(d)
    return result


def set_source_topics(source_id, topic_ids):
    """Replace the topic tags on a PDF source with the given list."""
    conn = get_conn()
    conn.execute("DELETE FROM notebook_source_topics WHERE source_id = ?", (source_id,))
    conn.executemany(
        "INSERT OR IGNORE INTO notebook_source_topics (source_id, topic_id) VALUES (?, ?)",
        [(source_id, tid) for tid in (topic_ids or [])],
    )
    conn.commit()
    conn.close()


def get_source_topic_ids(source_ids):
    """Union of topic_ids tagged on any of the given source PDFs."""
    if not source_ids:
        return []
    conn = get_conn()
    ph = ",".join("?" * len(source_ids))
    rows = conn.execute(
        f"SELECT DISTINCT topic_id FROM notebook_source_topics WHERE source_id IN ({ph})",
        list(source_ids),
    ).fetchall()
    conn.close()
    return [r["topic_id"] for r in rows]


def get_unit_topics(unit_id):
    """All topics in a unit (id, name, subject), for the source-tagging dropdown."""
    conn = get_conn()
    rows = conn.execute("""
        SELECT t.id, t.name, s.name AS subject_name
        FROM   topics t
        JOIN   subjects s ON t.subject_id = s.id
        WHERE  s.unit_id = ?
        ORDER  BY s.name, t.name
    """, (unit_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_minor_topics_for_topics(topic_ids):
    """Micro-topics under the given topics, each with quiz question_count and
    accuracy. This is the deterministic targeting source for topic-anchored
    quiz generation (untested = question_count 0; weakest = low accuracy)."""
    if not topic_ids:
        return []
    conn = get_conn()
    ph = ",".join("?" * len(topic_ids))
    rows = conn.execute(f"""
        SELECT mt.id, mt.name,
               t.id   AS topic_id,   t.name AS topic_name,
               s.name AS subject_name,
               COUNT(DISTINCT q.id) AS question_count,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_count,
               tr.next_due
        FROM   minor_topics mt
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN topic_reviews tr ON tr.minor_topic_id = mt.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  t.id IN ({ph})
        GROUP  BY mt.id
        ORDER  BY s.name, t.name, mt.name
    """, list(topic_ids)).fetchall()
    conn.close()
    today = date.today().isoformat()
    result = []
    for r in rows:
        d = dict(r)
        qc = d["question_count"] or 0
        cc = d["correct_count"] or 0
        d["accuracy"] = round(cc / qc * 100, 1) if qc else None
        d["due"] = bool(d["next_due"]) and d["next_due"] <= today
        result.append(d)
    return result


def add_notebook_source(notebook_id, task_id, filename, unit, title):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO notebook_sources (notebook_id, task_id, filename, unit, title) VALUES (?, ?, ?, ?, ?)",
        (notebook_id, task_id, filename, unit, title),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def update_source_text(source_id, extracted_text):
    conn = get_conn()
    conn.execute(
        "UPDATE notebook_sources SET extracted_text = ?, extracted_at = datetime('now', 'localtime') WHERE id = ?",
        (extracted_text, source_id),
    )
    conn.commit()
    conn.close()


def delete_notebook_source(source_id):
    conn = get_conn()
    conn.execute("DELETE FROM notebook_sources WHERE id = ?", (source_id,))
    conn.commit()
    conn.close()


def get_notebook_source_texts(notebook_id):
    """Return list of dicts with id, title, filename, extracted_text for sources that have text."""
    conn = get_conn()
    rows = conn.execute("""
        SELECT id, title, filename, unit, extracted_text
        FROM   notebook_sources
        WHERE  notebook_id = ? AND extracted_text IS NOT NULL
    """, (notebook_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]



def get_notebook_unit_id(notebook_id):
    """Return the unit_id for a given notebook, or None."""
    conn = get_conn()
    row = conn.execute("SELECT unit_id FROM notebooks WHERE id = ?", (notebook_id,)).fetchone()
    conn.close()
    return row["unit_id"] if row else None

