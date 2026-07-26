"""Study brief and today-brief generation (text summaries + prompts)."""

import json
from datetime import datetime

from .core import get_conn
from .minor_topics import _fetch_minor_topics_for_outcomes


# ── Dashboard: Study Brief ────────────────────────────────────────────────────

def get_study_brief():
    conn = get_conn()
    now = datetime.now()

    outcome_rows = conn.execute("""
        SELECT lo.id, lo.name, lo.bloom_level,
               t.name  AS topic_name,
               s.name  AS subject_name,
               COUNT(q.id) AS total_attempts,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_attempts,
               MAX(q.created_at) AS last_attempted
        FROM   learning_outcomes lo
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.outcome_id = lo.id
        GROUP  BY lo.id
    """).fetchall()

    bloom_rows = conn.execute("""
        SELECT q.bloom_level,
               COUNT(*) AS total,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct
        FROM   questions q
        GROUP  BY q.bloom_level
    """).fetchall()
    conn.close()

    bloom_summary = {}
    for r in bloom_rows:
        total   = r["total"]
        correct = r["correct"]
        bloom_summary[r["bloom_level"]] = {
            "accuracy": round(correct / total * 100, 1) if total else 0,
            "total":    total,
            "correct":  correct,
        }

    all_outcomes = []
    for r in outcome_rows:
        row = dict(r)
        if not row["total_attempts"]:
            row.update(accuracy=None, urgency=None, days_since=None,
                       review_interval=None, overdue_by=0)
            all_outcomes.append(row)
            continue

        acc        = row["correct_attempts"] / row["total_attempts"]
        last       = datetime.fromisoformat(row["last_attempted"])
        days_since = (now - last).days

        if   acc < 0.50: interval = 1
        elif acc < 0.70: interval = 3
        elif acc < 0.85: interval = 7
        else:            interval = 14

        row["accuracy"]        = round(acc * 100, 1)
        row["days_since"]      = days_since
        row["review_interval"] = interval
        row["overdue_by"]      = max(0, days_since - interval)

        if   days_since >= interval * 2: row["urgency"] = "high"
        elif days_since >= interval:     row["urgency"] = "medium"
        else:                            row["urgency"] = "none"

        all_outcomes.append(row)

    with_data   = [o for o in all_outcomes if o["accuracy"] is not None]
    avg_accuracy = (
        round(sum(o["accuracy"] for o in with_data) / len(with_data), 1)
        if with_data else None
    )

    critical = sorted(
        [o for o in with_data if o["urgency"] == "high"],
        key=lambda x: (-x["overdue_by"], x["accuracy"]),
    )[:6]

    coming_up = sorted(
        [o for o in with_data if o["urgency"] == "medium"],
        key=lambda x: (x["accuracy"], -x["days_since"]),
    )[:5]

    critical_ids = {o["id"] for o in critical}
    weakest = sorted(
        [o for o in with_data
         if o["total_attempts"] >= 3 and o["id"] not in critical_ids],
        key=lambda x: x["accuracy"],
    )[:5]

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "summary": {
            "total_outcomes":     len(all_outcomes),
            "outcomes_with_data": len(with_data),
            "avg_accuracy":       avg_accuracy,
            "critical_count":     len(critical),
            "coming_up_count":    len(coming_up),
        },
        "critical":     critical,
        "coming_up":    coming_up,
        "weakest":      weakest,
        "bloom_summary": bloom_summary,
    }


# ── Dashboard: Today's Brief ──────────────────────────────────────────────────

def get_today_brief():
    conn = get_conn()
    now = datetime.now()

    outcome_rows = conn.execute("""
        SELECT lo.id, lo.name, lo.bloom_level,
               t.name  AS topic_name,
               s.name  AS subject_name,
               COUNT(q.id) AS total_attempts,
               SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct_attempts,
               MAX(q.created_at) AS last_attempted
        FROM   learning_outcomes lo
        JOIN   topics   t ON lo.topic_id  = t.id
        JOIN   subjects s ON t.subject_id = s.id
        LEFT   JOIN questions q ON q.outcome_id = lo.id
        GROUP  BY lo.id
        HAVING total_attempts > 0
    """).fetchall()

    bloom_rows = conn.execute("""
        SELECT bloom_level,
               COUNT(*) AS total,
               SUM(CASE WHEN correct_answer = user_answer THEN 1 ELSE 0 END) AS correct
        FROM   questions
        GROUP  BY bloom_level
    """).fetchall()

    outcome_ids = [r["id"] for r in outcome_rows]
    ratings_by_outcome = {}
    if outcome_ids:
        placeholders = ",".join("?" * len(outcome_ids))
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

    bloom_summary = {}
    for r in bloom_rows:
        t = r["total"]
        c = r["correct"]
        bloom_summary[r["bloom_level"]] = {
            "accuracy": round(c / t * 100, 1) if t else 0,
            "total": t, "correct": c,
        }

    worst_bloom = (
        min(bloom_summary, key=lambda l: bloom_summary[l]["accuracy"])
        if bloom_summary else None
    )

    scored = []
    for r in outcome_rows:
        row = dict(r)
        acc      = row["correct_attempts"] / row["total_attempts"]
        last     = datetime.fromisoformat(row["last_attempted"])
        days_ago = (now - last).days

        if   acc < 0.50: interval = 1
        elif acc < 0.70: interval = 3
        elif acc < 0.85: interval = 7
        else:            interval = 14

        row["accuracy"]        = round(acc * 100, 1)
        row["days_since"]      = days_ago
        row["review_interval"] = interval
        row["overdue_by"]      = max(0, days_ago - interval)

        r_data = ratings_by_outcome.get(row["id"], {})
        row["before_rating"]  = r_data.get("before")
        row["after_rating"]   = r_data.get("after")
        row["minor_topics"]   = minor_topics_by_outcome.get(row["id"], [])

        if row["before_rating"] and row["after_rating"]:
            row["confidence_delta"] = {
                "mechanism": row["after_rating"]["mechanism"] - row["before_rating"]["mechanism"],
                "structure": row["after_rating"]["structure"] - row["before_rating"]["structure"],
            }
        else:
            row["confidence_delta"] = None

        # Priority score: quiz weakness (45%) + overdue (30%) + confidence gap (25%)
        quiz_w    = 1.0 - acc
        overdue_w = min(row["overdue_by"] / 7.0, 1.0)
        if row["before_rating"]:
            avg_raw  = (row["before_rating"]["mechanism"] + row["before_rating"]["structure"]) / 2
            conf_w   = 1.0 - (avg_raw - 1) / 4  # 1/5 → 1.0, 5/5 → 0.0
        else:
            conf_w = 0.35  # neutral-low if no self-rating

        row["priority_score"] = round(quiz_w * 0.45 + overdue_w * 0.30 + conf_w * 0.25, 4)
        row["summary_line"]   = _brief_summary_line(row)
        scored.append(row)

    top3 = sorted(scored, key=lambda x: -x["priority_score"])[:3]

    return {
        "generated_at":         now.strftime("%Y-%m-%d %H:%M"),
        "bloom_summary":        bloom_summary,
        "worst_bloom":          worst_bloom,
        "top3":                 top3,
        "session_prompt":       _brief_session_prompt(top3, worst_bloom, bloom_summary),
        "total_outcomes_scored": len(scored),
    }


def _brief_summary_line(o):
    acc    = o["accuracy"]
    before = o.get("before_rating")
    overdue = o.get("overdue_by", 0)

    if before:
        avg_conf = (before["mechanism"] + before["structure"]) / 2

        if acc < 65 and avg_conf >= 3.5:
            return (f"Overconfidence gap — quiz score ({acc}%) doesn't match your rated "
                    f"confidence ({avg_conf:.1f}/5). Prioritise this outcome.")
        if acc >= 75 and avg_conf < 2.5:
            return (f"Underestimating yourself — quiz accuracy ({acc}%) is stronger than "
                    f"you feel ({avg_conf:.1f}/5). A confidence boost review will help.")
        if acc < 65 and avg_conf < 3:
            weak_dim = "mechanism" if before["mechanism"] < before["structure"] else "structural"
            return (f"Core gap in {weak_dim} understanding — build the process model "
                    f"before practising recall.")
        if acc < 75:
            return f"Moderate weakness at {acc}% — review the specific question types you got wrong."
        if overdue > 0:
            return f"Good accuracy ({acc}%) but {overdue}d overdue — a quick consolidation pass."
        return f"Solid at {acc}% — periodic check to maintain retention."

    # No self-rating — quiz-only summary
    if acc < 60:
        return f"High priority — quiz accuracy is only {acc}%. Needs structured review."
    if acc < 75:
        return f"Moderate weakness at {acc}% — review missed questions to find the pattern."
    if overdue > 0:
        return f"Good accuracy ({acc}%) but {overdue}d overdue — consolidation due."
    return f"Performing well at {acc}% — maintain with periodic review."


def _brief_session_prompt(top3, worst_bloom, bloom_summary):
    if not top3:
        return "No outcomes with sufficient data to generate a session prompt."

    today = datetime.now().strftime("%Y-%m-%d")

    # ── BLOOM'S GAPS block ────────────────────────────────────────
    worst_data  = bloom_summary.get(worst_bloom, {})
    worst_acc   = f"{worst_data.get('accuracy', 0):.1f}"
    worst_total = worst_data.get("total", 0)

    def bloom_acc(level):
        d = bloom_summary.get(level)
        return f"{d['accuracy']:.1f}%" if d else "n/a"

    bloom_gaps = (
        f"BLOOM'S GAPS\n"
        f"Weakest level: {worst_bloom} ({worst_acc}% across {worst_total} questions)\n"
        f"Full breakdown: Recall {bloom_acc('recall')} | "
        f"Application {bloom_acc('application')} | "
        f"Integration {bloom_acc('integration')}"
    )

    # ── TOP OUTCOMES block ────────────────────────────────────────
    outcome_blocks = []
    seen_names = set()
    for i, o in enumerate(top3, 1):
        overdue_str = (
            f"{o['overdue_by']} days" if o["overdue_by"] > 0 else "not overdue"
        )

        name = o["name"]
        if name in seen_names:
            header = f"{i}. ↳ same outcome ({o['subject_name']} — {o['topic_name']})"
        else:
            header = f"{i}. {name} ({o['subject_name']} — {o['topic_name']})"
            seen_names.add(name)

        lines = [
            header,
            f"   Diagnosis: {o['summary_line']}",
            f"   Quiz accuracy: {o['accuracy']:.1f}% | Bloom's level: {o['bloom_level']}",
            f"   Overdue by: {overdue_str}",
        ]

        before = o.get("before_rating")
        if before:
            conf_line = (
                f"   Confidence — Mechanism: {before['mechanism']}/5, "
                f"Structure: {before['structure']}/5"
            )
            delta = o.get("confidence_delta")
            if delta:
                m_delta = delta["mechanism"]
                s_delta = delta["structure"]
                conf_line += (
                    f" (Δ M:{m_delta:+d} S:{s_delta:+d} since last session)"
                )
            lines.append(conf_line)

        minor_topics = o.get("minor_topics", [])
        if minor_topics:
            mt_lines = []
            for mt in minor_topics:
                status = "covered" if mt["covered"] else "not tested"
                if mt.get("latest_mechanism") is not None:
                    conf = (f"M:{mt['latest_mechanism']}/5 S:{mt['latest_structure']}/5"
                            f" [{mt['latest_phase']}]")
                else:
                    conf = "unrated"
                mt_lines.append(f"     • {mt['name']} [{status}] — confidence: {conf}")
            lines.append("   Minor topics:\n" + "\n".join(mt_lines))

        outcome_blocks.append("\n".join(lines))

    outcomes_text = "\n\n".join(outcome_blocks)

    # ── TUTOR INSTRUCTIONS block ──────────────────────────────────
    if worst_bloom == "recall":
        bloom_instruction = (
            "Prioritise Recall Anchor Cards (Phase 4B). "
            "Use straightforward retrieval questions before pushing to application."
        )
    elif worst_bloom == "application":
        bloom_instruction = (
            "Use Maieutics (Phase 3, Step C) with case-based scenarios "
            "rather than abstract mechanism questions."
        )
    else:
        bloom_instruction = (
            "Emphasise Elenchus and Devil's Advocate (Phase 3, Steps B and F). "
            "Push beyond recall into edge cases and contradictions."
        )

    tutor_instructions = (
        f"TUTOR INSTRUCTIONS\n"
        f"- This is a review session. Skip the Process Map (Phase 1) unless the student asks for it.\n"
        f"- Bloom's gap is {worst_bloom}. {bloom_instruction}\n"
        f"- Start with outcome #1. Work through each in order unless the student redirects."
    )

    # Build micro-topic rating template lines
    micro_template_lines = []
    seen_mt_names = set()
    for o in top3:
        for mt in o.get("minor_topics", []):
            if mt["name"] not in seen_mt_names:
                seen_mt_names.add(mt["name"])
                micro_template_lines.append(
                    f"  {mt['name']} ({o['name']}): Mechanism [1-5]/5, Structure [1-5]/5"
                )
    micro_template = (
        "\nMicro-topic ratings:\n" + "\n".join(micro_template_lines)
        if micro_template_lines else ""
    )

    return (
        f"--- STUDY TRACKER BRIEF ---\n"
        f"Date: {today}\n\n"
        f"{bloom_gaps}\n\n"
        f"TOP OUTCOMES TO REVIEW\n"
        f"{outcomes_text}\n\n"
        f"{tutor_instructions}\n"
        f"--- END BRIEF ---\n\n"
        f"When this session is complete, produce a Study Tracker Update Block in exactly this format:\n\n"
        f"--- STUDY TRACKER UPDATE ---\n"
        f"Session date: {today}\n"
        f"Macro-topic ratings:\n"
        f"  [Full outcome name exactly as written above]: Mechanism [1-5]/5, Structure [1-5]/5\n"
        f"  (one line per outcome covered){micro_template}\n"
        f"LOs flagged as shaky: [outcome name, or \"none\"]\n"
        f"Recommended next review: [outcome name] — [tomorrow / 3 days / 1 week / 2 weeks]\n"
        f"Paste this into your Study Tracker.\n"
        f"--- END UPDATE ---\n\n"
        f"Rules for the Update Block:\n"
        f"- Use outcome names exactly as written in this brief — do not paraphrase or shorten.\n"
        f"- Include every micro-topic listed above under Micro-topic ratings, "
        f"with the parent outcome name in parentheses.\n"
        f"- Rate each item 1–5 based on how confidently the student demonstrated understanding."
    )

