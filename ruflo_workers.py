"""
ruflo_workers.py
────────────────
Background workers for the study planner.
These can be triggered manually via API endpoints or run on a schedule.
"""

import logging
from typing import Optional

import database as db
import ruflo_client as rc

logger = logging.getLogger(__name__)


def run_gap_detector(unit_id: Optional[int] = None) -> dict:
    """
    Scan outcomes for three gap types:
    - untested: zero questions
    - bloom_gap: only recall-level questions
    - slipping: high confidence but dropping accuracy
    """
    conn = db.get_conn()
    gaps = {"untested": [], "bloom_gap": [], "slipping": []}

    outcomes = conn.execute("""
        SELECT lo.id, lo.name, lo.bloom_level,
               t.name as topic_name, s.unit_id
        FROM learning_outcomes lo
        JOIN topics t ON t.id = lo.topic_id
        JOIN subjects s ON s.id = t.subject_id
        WHERE (? IS NULL OR s.unit_id = ?)
    """, (unit_id, unit_id)).fetchall()

    for o in outcomes:
        oid = o["id"]

        q_rows = conn.execute("""
            SELECT bloom_level,
                   SUM(CASE WHEN correct_answer = user_answer THEN 1 ELSE 0 END) as correct,
                   COUNT(*) as total
            FROM questions WHERE outcome_id = ?
            GROUP BY bloom_level
        """, (oid,)).fetchall()

        total_questions = sum(r["total"] for r in q_rows)

        if total_questions == 0:
            gaps["untested"].append({
                "id": oid, "name": o["name"], "topic": o["topic_name"]
            })
            continue

        bloom_levels = {r["bloom_level"] for r in q_rows}
        if bloom_levels == {"recall"}:
            gaps["bloom_gap"].append({
                "id": oid, "name": o["name"], "topic": o["topic_name"],
                "note": "Only recall-level questions",
            })

        conf = conn.execute("""
            SELECT AVG((mechanism + structure) / 2.0) as avg_conf
            FROM confidence_ratings WHERE outcome_id = ?
            ORDER BY rated_at DESC LIMIT 1
        """, (oid,)).fetchone()

        recent_acc = conn.execute("""
            SELECT ROUND(100.0 * SUM(CASE WHEN correct_answer = user_answer THEN 1 ELSE 0 END)
                         / COUNT(*)) as acc
            FROM questions WHERE outcome_id = ?
            ORDER BY created_at DESC LIMIT 10
        """, (oid,)).fetchone()

        if (conf and conf["avg_conf"] and conf["avg_conf"] >= 4.0
                and recent_acc and recent_acc["acc"] and recent_acc["acc"] < 55):
            gaps["slipping"].append({
                "id": oid, "name": o["name"], "topic": o["topic_name"],
                "confidence": round(conf["avg_conf"], 1),
                "recent_accuracy": recent_acc["acc"],
            })

    conn.close()

    total = sum(len(v) for v in gaps.values())
    if rc.is_ruflo_available() and total > 0:
        summary = (
            f"Gap scan unit {unit_id}: "
            f"{len(gaps['untested'])} untested, "
            f"{len(gaps['bloom_gap'])} bloom gaps, "
            f"{len(gaps['slipping'])} slipping."
        )
        rc.memory_store(
            key=f"gaps:unit{unit_id}:{_ts()}",
            content=summary,
            namespace="gap-alerts",
            metadata={"unit_id": unit_id},
        )

    return gaps


def run_focus_prewarmer(unit_id: Optional[int] = None) -> dict:
    """Pre-compute tomorrow's focus list from gap detection results."""
    gaps = run_gap_detector(unit_id)

    priority_outcome_ids = (
        [g["id"] for g in gaps["slipping"]]
        + [g["id"] for g in gaps["untested"][:5]]
    )

    if not priority_outcome_ids:
        return {"prewarmed": False, "reason": "no priority outcomes"}

    conn = db.get_conn()
    placeholders = ",".join("?" * len(priority_outcome_ids))
    minor_topics = conn.execute(f"""
        SELECT mt.id, mt.name
        FROM minor_topics mt
        WHERE mt.outcome_id IN ({placeholders})
        LIMIT 8
    """, priority_outcome_ids).fetchall()
    conn.close()

    topic_ids = [mt["id"] for mt in minor_topics]

    if rc.is_ruflo_available():
        rc.memory_store(
            key=f"prewarmed-focus:unit{unit_id}",
            content=f"Tomorrow focus (unit {unit_id}): {[mt['name'] for mt in minor_topics]}",
            namespace="daily-focus",
            metadata={"unit_id": unit_id, "topic_ids": topic_ids},
        )

    return {"prewarmed": True, "topic_ids": topic_ids, "count": len(topic_ids)}


def run_token_budget_check(budget_limit: int = 500_000) -> dict:
    """Check cumulative token usage against budget."""
    summary = rc.cost_summary()
    total = summary.get("total_tokens", 0)
    over_budget = total > budget_limit

    if over_budget and rc.is_ruflo_available():
        rc.memory_store(
            key=f"budget-alert:{_ts()}",
            content=f"TOKEN BUDGET ALERT: {total:,} / {budget_limit:,}",
            namespace="worker-logs",
        )
        logger.warning("Token budget exceeded: %d / %d", total, budget_limit)

    return {
        "total_tokens": total,
        "budget_limit": budget_limit,
        "over_budget": over_budget,
        "workflows": summary.get("workflows", {}),
    }


def _ts() -> str:
    import time
    return str(int(time.time()))