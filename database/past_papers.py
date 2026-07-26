"""Past exam paper storage and style-example sampling."""

import json

from .core import get_conn


# ── Past Papers ────────────────────────────────────────────────────────────────

def get_past_papers(unit_id=None):
    conn = get_conn()
    where  = "WHERE unit_id = ?" if unit_id else ""
    params = [unit_id] if unit_id else []
    rows = conn.execute(
        f"SELECT id, filename, title, created_at FROM past_papers {where} ORDER BY created_at DESC",
        params
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def add_past_paper(filename, title, extracted_questions_json, unit_id=None):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO past_papers (filename, title, extracted_questions, unit_id) VALUES (?, ?, ?, ?)",
        (filename, title, extracted_questions_json, unit_id)
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid

def delete_past_paper(paper_id):
    conn = get_conn()
    conn.execute("DELETE FROM past_papers WHERE id = ?", (paper_id,))
    conn.commit()
    conn.close()

def get_past_paper_examples(limit=10, unit_id=None, sample=20):
    """Return a random sample of questions from past papers for style injection.

    Randomly samples across the full question pool so Claude sees a representative
    spread of question types, not just the first few from each paper.

    When unit_id is provided, only past papers tagged to that unit are used.
    """
    import random as _random
    conn = get_conn()
    if unit_id is not None:
        rows = conn.execute(
            "SELECT extracted_questions FROM past_papers WHERE unit_id = ? ORDER BY created_at DESC LIMIT ?",
            (unit_id, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT extracted_questions FROM past_papers ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    all_qs = []
    for r in rows:
        try:
            qs = json.loads(r["extracted_questions"] or "[]")
            # Only include questions that have all four options populated
            qs = [q for q in qs if q.get("option_a") and q.get("option_b")
                                  and q.get("option_c") and q.get("option_d")]
            all_qs.extend(qs)
        except Exception:
            pass
    if len(all_qs) <= sample:
        return all_qs
    return _random.sample(all_qs, sample)

