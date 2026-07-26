"""Minor (micro) topic storage, the Free Micro-Topics bucket, and dedup."""

import json
import sqlite3

from datetime import date

from .core import get_conn


FREE_BUCKET_NAME = "Free Micro-Topics"

def get_or_create_free_outcome(unit_id: int) -> int:
    """Find or create the special 'Free Micro-Topics' subject→topic→outcome chain
    for the given unit. Returns the learning_outcome id."""
    conn = get_conn()
    # Subject
    row = conn.execute(
        "SELECT id FROM subjects WHERE name = ? AND unit_id = ?",
        (FREE_BUCKET_NAME, unit_id)
    ).fetchone()
    if row:
        subject_id = row["id"]
    else:
        cur = conn.execute(
            "INSERT INTO subjects (name, unit_id) VALUES (?, ?)",
            (FREE_BUCKET_NAME, unit_id)
        )
        subject_id = cur.lastrowid

    # Topic
    row = conn.execute(
        "SELECT id FROM topics WHERE name = ? AND subject_id = ?",
        (FREE_BUCKET_NAME, subject_id)
    ).fetchone()
    if row:
        topic_id = row["id"]
    else:
        cur = conn.execute(
            "INSERT INTO topics (name, subject_id) VALUES (?, ?)",
            (FREE_BUCKET_NAME, subject_id)
        )
        topic_id = cur.lastrowid

    # Learning outcome
    row = conn.execute(
        "SELECT id FROM learning_outcomes WHERE name = ? AND topic_id = ?",
        (FREE_BUCKET_NAME, topic_id)
    ).fetchone()
    if row:
        outcome_id = row["id"]
    else:
        cur = conn.execute(
            "INSERT INTO learning_outcomes (name, topic_id, bloom_level) VALUES (?, ?, 'recall')",
            (FREE_BUCKET_NAME, topic_id)
        )
        outcome_id = cur.lastrowid

    conn.commit()
    conn.close()
    return outcome_id


def get_free_minor_topics(unit_id: int) -> list:
    """Return all free micro-topics for the unit, sorted by name."""
    conn = get_conn()
    row = conn.execute(
        """SELECT lo.id AS outcome_id FROM learning_outcomes lo
           JOIN topics t ON lo.topic_id = t.id
           JOIN subjects s ON t.subject_id = s.id
           WHERE lo.name = ? AND s.unit_id = ? AND s.name = ?""",
        (FREE_BUCKET_NAME, unit_id, FREE_BUCKET_NAME)
    ).fetchone()
    if not row:
        conn.close()
        return []
    rows = conn.execute(
        """SELECT mt.id, mt.name,
                  COUNT(q.id) AS question_count,
                  SUM(q.correct_answer = q.user_answer) AS correct_count
           FROM minor_topics mt
           LEFT JOIN questions q ON q.minor_topic_id = mt.id
           WHERE mt.outcome_id = ?
           GROUP BY mt.id ORDER BY mt.name""",
        (row["outcome_id"],)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        qc = d["question_count"] or 0
        cc = d["correct_count"] or 0
        d["accuracy"] = round(cc / qc * 100, 1) if qc else None
        result.append(d)
    return result



# ── Minor Topics ──────────────────────────────────────────────────────────────

def save_minor_topics(outcome_id, names, source_pdf=None):
    conn = get_conn()
    conn.executemany(
        "INSERT INTO minor_topics (outcome_id, name, source_pdf) VALUES (?, ?, ?)",
        [(outcome_id, name, source_pdf) for name in names],
    )
    conn.commit()
    conn.close()


def _sibling_ids(conn, outcome_id):
    """Return all outcome IDs that share the same name and topic_id (same outcome, different bloom levels)."""
    row = conn.execute(
        "SELECT name, topic_id FROM learning_outcomes WHERE id = ?", (outcome_id,)
    ).fetchone()
    if not row:
        return [outcome_id]
    sibs = conn.execute(
        "SELECT id FROM learning_outcomes WHERE name = ? AND topic_id = ?",
        (row["name"], row["topic_id"]),
    ).fetchall()
    return [s["id"] for s in sibs]


def get_minor_topics(outcome_id):
    conn = get_conn()
    sib_ids = _sibling_ids(conn, outcome_id)
    ph = ",".join("?" * len(sib_ids))
    rows = conn.execute(f"""
        SELECT mt.id, mt.name, mt.source_pdf, mt.created_at,
               COUNT(q.id) AS question_count
        FROM   minor_topics mt
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  mt.outcome_id IN ({ph})
        GROUP  BY mt.id
        ORDER  BY mt.name
    """, sib_ids).fetchall()
    conn.close()
    result = [dict(r) for r in rows]
    for r in result:
        r["covered"] = r["question_count"] > 0
    return result


def delete_minor_topic(minor_topic_id):
    conn = get_conn()
    conn.execute("DELETE FROM minor_topics WHERE id = ?", (minor_topic_id,))
    conn.commit()
    conn.close()


def dedup_minor_topics():
    """
    Within each sibling group (same LO name + topic), keep only one record per
    minor topic name — the oldest one (lowest id). Deletes all duplicates.
    Returns the count of deleted rows.
    """
    conn = get_conn()
    # Find all sibling groups
    groups = conn.execute("""
        SELECT lo.name, lo.topic_id, GROUP_CONCAT(lo.id) AS outcome_ids
        FROM   learning_outcomes lo
        GROUP  BY lo.name, lo.topic_id
        HAVING COUNT(*) > 1
    """).fetchall()

    deleted = 0
    for g in groups:
        sib_ids = [int(x) for x in g["outcome_ids"].split(",")]
        ph = ",".join("?" * len(sib_ids))
        # For each unique minor topic name in this sibling group, keep the lowest id
        rows = conn.execute(f"""
            SELECT name, MIN(id) AS keep_id
            FROM   minor_topics
            WHERE  outcome_id IN ({ph})
            GROUP  BY name
        """, sib_ids).fetchall()
        keep_ids = [r["keep_id"] for r in rows]
        if not keep_ids:
            continue
        keep_ph = ",".join("?" * len(keep_ids))
        # Re-point any FK references (questions) from duplicate rows to the kept row,
        # one duplicate at a time, so we don't violate the FK constraint on delete.
        dup_rows = conn.execute(f"""
            SELECT id FROM minor_topics
            WHERE  outcome_id IN ({ph})
            AND    id NOT IN ({keep_ph})
        """, sib_ids + keep_ids).fetchall()
        for dup in dup_rows:
            dup_id = dup["id"]
            # Find the kept sibling for this specific duplicate's name
            name_row = conn.execute("SELECT name FROM minor_topics WHERE id = ?", (dup_id,)).fetchone()
            if name_row:
                kept = conn.execute(f"""
                    SELECT id FROM minor_topics
                    WHERE  name = ? AND id IN ({keep_ph})
                    LIMIT 1
                """, [name_row["name"]] + keep_ids).fetchone()
                if kept:
                    conn.execute(
                        "UPDATE questions SET minor_topic_id = ? WHERE minor_topic_id = ?",
                        (kept["id"], dup_id),
                    )
        result = conn.execute(f"""
            DELETE FROM minor_topics
            WHERE  outcome_id IN ({ph})
            AND    id NOT IN ({keep_ph})
        """, sib_ids + keep_ids)
        deleted += result.rowcount

    conn.commit()
    conn.close()
    return deleted


def get_all_minor_topics(unit_id=None):
    conn = get_conn()
    unit_filter = "AND s.unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    rows = conn.execute(f"""
        SELECT mt.id, mt.name, mt.outcome_id, mt.no_content,
               lo.name       AS outcome_name,
               lo.bloom_level,
               t.id          AS topic_id,
               t.name        AS topic_name,
               s.id          AS subject_id,
               s.name        AS subject_name,
               COUNT(DISTINCT q.id) AS question_count,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_count,
               tr.next_due,
               (SELECT AVG((mtr.mechanism + mtr.structure) / 2.0)
                FROM minor_topic_ratings mtr
                WHERE mtr.minor_topic_id = mt.id AND mtr.phase = 'after') AS avg_conf
        FROM   minor_topics mt
        JOIN   learning_outcomes lo ON mt.outcome_id = lo.id
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN topic_reviews tr ON tr.minor_topic_id = mt.id
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  1=1 {unit_filter}
        GROUP  BY mt.id
        ORDER  BY s.name, t.name, lo.name, mt.name
    """, params).fetchall()
    conn.close()
    today = date.today().isoformat()
    result = []
    for r in rows:
        row = dict(r)
        qc = row["question_count"] or 0
        cc = row["correct_count"] or 0
        row["accuracy"] = round(cc / qc * 100, 1) if qc else None
        row["due"] = bool(row["next_due"]) and row["next_due"] <= today
        result.append(row)
    return result


def set_minor_topic_no_content(minor_topic_id: int, value: bool):
    conn = get_conn()
    conn.execute(
        "UPDATE minor_topics SET no_content = ? WHERE id = ?",
        (1 if value else 0, minor_topic_id),
    )
    conn.commit()
    conn.close()


def save_minor_topic_ratings(ratings):
    conn = get_conn()
    conn.executemany("""
        INSERT INTO minor_topic_ratings (minor_topic_id, phase, mechanism, structure)
        VALUES (:minor_topic_id, :phase, :mechanism, :structure)
    """, ratings)
    conn.commit()
    conn.close()


def _fetch_minor_topics_for_outcomes(conn, outcome_ids):
    """
    For each requested outcome_id, return minor topics from the whole sibling group
    (outcomes sharing the same name and topic_id — i.e. the same LO at different bloom levels).
    """
    if not outcome_ids:
        return {}

    ph = ",".join("?" * len(outcome_ids))

    # Get name+topic_id for every requested outcome
    meta = conn.execute(
        f"SELECT id, name, topic_id FROM learning_outcomes WHERE id IN ({ph})",
        outcome_ids,
    ).fetchall()

    # Expand to siblings for each unique (name, topic_id) group
    groups = {}   # (name, topic_id) -> [all sibling outcome_ids]
    for m in meta:
        key = (m["name"], m["topic_id"])
        if key not in groups:
            sibs = conn.execute(
                "SELECT id FROM learning_outcomes WHERE name = ? AND topic_id = ?", key
            ).fetchall()
            groups[key] = [s["id"] for s in sibs]

    # Reverse maps
    sib_to_key = {sid: key for key, sids in groups.items() for sid in sids}
    key_to_originals = {}
    for m in meta:
        key = (m["name"], m["topic_id"])
        key_to_originals.setdefault(key, []).append(m["id"])

    all_sib_ids = list(sib_to_key.keys())
    if not all_sib_ids:
        return {}

    ph2 = ",".join("?" * len(all_sib_ids))
    rows = conn.execute(f"""
        SELECT mt.id, mt.outcome_id, mt.name,
               COUNT(q.id) AS question_count,
               (SELECT mechanism FROM minor_topic_ratings
                WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_mechanism,
               (SELECT structure  FROM minor_topic_ratings
                WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_structure,
               (SELECT phase      FROM minor_topic_ratings
                WHERE minor_topic_id = mt.id ORDER BY id DESC LIMIT 1) AS latest_phase
        FROM   minor_topics mt
        LEFT   JOIN questions q ON q.minor_topic_id = mt.id
        WHERE  mt.outcome_id IN ({ph2})
        GROUP  BY mt.id
        ORDER  BY mt.name
    """, all_sib_ids).fetchall()

    by_outcome = {}
    for r in rows:
        key = sib_to_key.get(r["outcome_id"])
        if key is None:
            continue
        mt_entry = {
            "id":               r["id"],
            "name":             r["name"],
            "question_count":   r["question_count"],
            "covered":          r["question_count"] > 0,
            "latest_mechanism": r["latest_mechanism"],
            "latest_structure": r["latest_structure"],
            "latest_phase":     r["latest_phase"],
        }
        for orig_id in key_to_originals.get(key, []):
            by_outcome.setdefault(orig_id, []).append(mt_entry)

    return by_outcome

