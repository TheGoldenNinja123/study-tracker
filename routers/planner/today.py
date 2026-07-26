"""Today view: merges planner tasks (today.json), spaced-repetition reviews,
deadline urgency, and tracker context into the unified daily plan."""

import json
from datetime import date as dt_date
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException

import database as db
from routers.planner.storage import (
    _apply_deleted_filter,
    _BREAKDOWNS_JSON,
    _build_topic_chunks,
    _CRITICAL_DAYS,
    _DELETED_JSON,
    _get_unit_folders,
    _load_breakdowns,
    _load_deleted_ids,
    _load_groups,
    _load_review_log,
    _load_units,
    _PLANNER_DIR,
    _PLANNER_JSON,
    _save_breakdowns,
    _save_deleted_ids,
    _save_groups,
    _save_review_log,
)

router = APIRouter()



@router.post("/api/planner/refresh", status_code=200)
def refresh_planner():
    """Clear deleted-task list and regenerate today.json from scratch."""
    import subprocess
    if _DELETED_JSON.exists():
        _DELETED_JSON.unlink()
    try:
        subprocess.run(
            ["node", str(_PLANNER_DIR / "planner" / "generate.js")],
            cwd=str(_PLANNER_DIR),
            timeout=60, capture_output=True,
        )
    except Exception:
        pass
    return {"ok": True}


@router.get("/api/planner/today")
def get_planner_today():
    if not _PLANNER_JSON.exists():
        return {"tasks": [], "date": None, "generated_at": None, "stale": False,
                "message": "No plan found. Run: cd ~/study-planner && node planner/generate.js"}

    raw  = json.loads(_PLANNER_JSON.read_text())
    today = dt_date.today().isoformat()
    stale = raw.get("date") != today

    # Filter out tasks deleted earlier this session
    deleted = _load_deleted_ids()
    if deleted:
        raw["tasks"] = [t for t in raw.get("tasks", []) if t.get("id") not in deleted]

    # Override daysUntil for lecture tasks + attach startDate / scheduledDay
    today_date = dt_date.today()
    from datetime import timedelta
    for task in raw.get("tasks", []):
        if task.get("type") != "lecture":
            continue
        est_days = task.get("estimatedDays")
        if not est_days:
            continue
        # Load sidecar to get createdDate and startDate
        created_str = task.get("createdDate")
        start_str   = task.get("startDate")
        fp = task.get("filePath")
        if fp and (not created_str or not start_str):
            try:
                sc = json.loads(Path(fp[:-4] + ".meta.json").read_text())
                if not created_str:
                    created_str = sc.get("createdDate")
                    if created_str:
                        task["createdDate"] = created_str
                if not start_str:
                    start_str = sc.get("startDate")
                    if start_str:
                        task["startDate"] = start_str
            except Exception:
                pass
        if not created_str:
            continue
        study_end         = dt_date.fromisoformat(created_str) + timedelta(days=est_days)
        task["daysUntil"] = (study_end - today_date).days
        task["critical"]  = task["daysUntil"] <= _CRITICAL_DAYS

        # Compute which study day we're on (0-indexed) for the Today page
        # Fall back to createdDate if no startDate (backward compat: old tasks show immediately)
        effective_start = dt_date.fromisoformat(start_str) if start_str else dt_date.fromisoformat(created_str)
        task["startDate"]    = effective_start.isoformat()
        task["scheduledDay"] = (today_date - effective_start).days  # negative = not yet started

    # Enrich tasks: pull tracker weak outcomes to annotate matching tasks
    try:
        tracker_weak = {o["name"].lower() for o in db.get_focus_planner_data()
                        if o["priority"] in ("critical", "quiz", "confidence")}
    except Exception:
        tracker_weak = set()

    for task in raw.get("tasks", []):
        title_lower = task.get("title", "").lower()
        task["tracker_flagged"] = any(w in title_lower for w in tracker_weak)

    # Merge grouped lecture tasks into combined group-tasks
    groups = _load_groups()
    if groups:
        tasks_by_id = {t["id"]: t for t in raw.get("tasks", [])}
        grouped_ids: set = set()
        group_tasks = []

        for g in groups:
            lec_ids = g.get("lectureIds", [])
            # Use sourceOrder for study sequence; fall back to lectureIds if not set
            source_order = g.get("sourceOrder") or lec_ids
            # Include only IDs present in source_order that exist in today's tasks
            lec_tasks = [tasks_by_id[lid] for lid in source_order if lid in tasks_by_id]
            if not lec_tasks:
                continue
            grouped_ids.update(lec_ids)

            # Merge minor topics in sequence order (deduplicate by topicName).
            # For each topic name, prefer the minor-topic entry whose DB source_pdf
            # matches the lecture task's file — this prevents cross-PDF contamination
            # when the planner's heading matcher linked the wrong DB row.
            from database.quiz_stats import _filename_keywords as _fkw2, _tokens_match as _tm2

            # Correct mismatched topic IDs: the node.js planner sometimes links a lecture
            # task's heading to a DB minor-topic from a DIFFERENT PDF. For each lecture task,
            # find its filename, then for each matchedTopic whose DB source_pdf doesn't
            # fuzzy-match that filename, find the correct DB row (same name, matching PDF).
            #
            # Build: topic_name.lower() → {lec_fname → correct topicId}
            _conn2 = db.get_conn()
            all_mt_rows = _conn2.execute(
                "SELECT id, name, source_pdf FROM minor_topics"
            ).fetchall()
            _conn2.close()
            # Index: normalised_name → list of (id, source_pdf)
            _name_to_ids: dict = {}
            for r in all_mt_rows:
                _name_to_ids.setdefault(r["name"].lower().strip(), []).append(
                    (r["id"], r["source_pdf"] or "")
                )

            def _best_topic_id_for_lec(topic_name: str, current_id: int, lec_task: dict) -> int:
                """Return the DB minor-topic ID whose source_pdf best matches this lecture."""
                lec_fp    = lec_task.get("filePath") or ""
                lec_fname = lec_fp.rsplit("/", 1)[-1] if lec_fp else ""
                if not lec_fname:
                    return current_id
                lf_kw = _fkw2(lec_fname)
                if not lf_kw:
                    return current_id
                candidates = _name_to_ids.get(topic_name.lower().strip(), [])
                for tid, sp in candidates:
                    if not sp:
                        continue
                    sp_kw = _fkw2(sp)
                    if not sp_kw:
                        continue
                    matched = sum(1 for w in sp_kw if any(_tm2(w, c) for c in lf_kw))
                    score = matched / len(sp_kw)
                    if score >= 0.40:
                        return tid
                return current_id  # no better match found

            # Merge in sourceOrder, correcting IDs and deduplicating by topic name
            seen: set = set()
            merged: list = []
            for lec in lec_tasks:
                lec_label = lec.get("title", lec.get("id", "")).replace("Study: ", "")
                for mt in lec.get("matchedTopics", []):
                    key = mt["topicName"].lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    mt = dict(mt)  # shallow copy — we always set sourceLabel
                    mt["sourceLabel"] = lec_label
                    # Correct the topicId if possible
                    current_id = mt.get("topicId")
                    if current_id:
                        corrected_id = _best_topic_id_for_lec(mt["topicName"], current_id, lec)
                        if corrected_id != current_id:
                            mt["topicId"] = corrected_id
                    merged.append(mt)

            est_days  = g.get("estimatedDays")
            # Compute scheduledDay for group (same gating as lecture tasks)
            g_start_str   = g.get("startDate")
            g_scheduled   = (today_date - dt_date.fromisoformat(g_start_str)).days if g_start_str else None
            # Use stored unitKey if available; fall back to majority vote from lecture tasks
            stored_key = g.get("unitKey", "")
            if stored_key:
                unit = stored_key
            else:
                units = [lec.get("unit", "UNKNOWN") for lec in lec_tasks]
                unit = max(set(units), key=units.count)

            # Count down from createdDate + estimatedDays, not the unit's assessment deadline
            created_str = g.get("createdDate")
            if created_str and est_days:
                created   = dt_date.fromisoformat(created_str)
                study_end = created + __import__("datetime").timedelta(days=est_days)
                days_until = (study_end - dt_date.today()).days
            else:
                days_until_vals = [lec["daysUntil"] for lec in lec_tasks if lec.get("daysUntil") is not None]
                days_until = min(days_until_vals) if days_until_vals else None

            group_tasks.append({
                "id":            g["id"],
                "type":          "group",
                "unit":          unit,
                "title":         g["name"],
                "description":   f"{len(lec_tasks)} PDF{'s' if len(lec_tasks) != 1 else ''} · {len(merged)} minor topic{'s' if len(merged) != 1 else ''}",
                "dueDate":       None,
                "daysUntil":     days_until,
                "critical":      days_until is not None and days_until <= _CRITICAL_DAYS,
                "difficulty":    max((lec.get("difficulty", 2) for lec in lec_tasks), default=2),
                "estimatedDays": est_days,
                "startDate":     g_start_str,
                "scheduledDay":  g_scheduled,
                "matchedTopics": merged,
                "topicChunks":   _build_topic_chunks(merged, est_days),
                "allChunks":     [],
                "chunk":         lec_tasks[0].get("chunk"),
                "majorTopic":    lec_tasks[0].get("majorTopic"),
                "minorTopic":    None,
                "week":          lec_tasks[0].get("week"),
                "tracker_flagged": any(lec.get("tracker_flagged", False) for lec in lec_tasks),
                "sourceLabels":  [lec.get("title", lec["id"]).replace("Study: ", "") for lec in lec_tasks],
                "sourceOrder":   [lec["id"] for lec in lec_tasks],
                "sources": [
                    {
                        "task_id":  lec["id"],
                        "filename": lec["filePath"].split("/")[-1] if lec.get("filePath") else None,
                        "unit":     lec.get("unit", ""),
                        "title":    lec.get("title", lec["id"]).replace("Study: ", ""),
                    }
                    for lec in lec_tasks if lec.get("filePath")
                ],
            })

        ungrouped = [t for t in raw.get("tasks", []) if t["id"] not in grouped_ids]
        raw["tasks"] = group_tasks + ungrouped

    # Attach breakdowns to deadline tasks
    breakdowns = _load_breakdowns()
    if breakdowns:
        for task in raw.get("tasks", []):
            bd = breakdowns.get(task["id"])
            if not bd:
                continue
            subtasks   = bd.get("subtasks", [])
            done_count = sum(1 for s in subtasks if s.get("completed"))
            task["breakdown"]       = bd
            task["subtaskProgress"] = {"done": done_count, "total": len(subtasks)}

    return {**raw, "stale": stale}


@router.get("/api/today")
def get_today():
    """Unified daily to-do list combining planner tasks, weak outcomes, and carry-overs."""
    from datetime import timedelta
    today_date = dt_date.today()
    yesterday  = (today_date - timedelta(days=1)).isoformat()
    items = []

    # ── 1. Assessment subtasks (all incomplete, ordered by dueDate) ──────────
    if _PLANNER_JSON.exists():
        planner_raw = json.loads(_PLANNER_JSON.read_text())
        deleted     = _load_deleted_ids()
        breakdowns  = _load_breakdowns()
        for task in planner_raw.get("tasks", []):
            if task.get("id") in deleted:
                continue
            bd = breakdowns.get(task["id"])
            if not bd:
                continue
            for sub in bd.get("subtasks", []):
                if sub.get("completed"):
                    continue
                due_str    = sub.get("dueDate")
                due_date   = dt_date.fromisoformat(due_str) if due_str else None
                days_until = (due_date - today_date).days if due_date else None
                # Only show if due today or overdue
                if days_until is None or days_until > 0:
                    continue
                items.append({
                    "type":        "subtask",
                    "id":          sub["id"],
                    "parentId":    task["id"],
                    "parentTitle": task["title"],
                    "title":       sub["title"],
                    "description": sub.get("description", ""),
                    "dueDate":     due_str,
                    "daysUntil":   days_until,
                    "unit":        task.get("unit", "UNKNOWN"),
                    "critical":    days_until is not None and days_until <= _CRITICAL_DAYS,
                    "order":       sub.get("order", 0),
                })

    # ── 2. Study tasks (lecture + group) — date-scheduled ───────────────────
    if _PLANNER_JSON.exists():
        full = get_planner_today()
        for task in full.get("tasks", []):
            if task.get("type") not in ("lecture", "group"):
                continue
            chunks = task.get("topicChunks", [])
            if not chunks:
                continue

            scheduled_day = task.get("scheduledDay")  # None for group tasks / tasks without startDate

            # For lecture tasks with a startDate, gate by date:
            # scheduledDay < 0  → startDate is in the future, not yet time to study
            # scheduledDay >= len(chunks) → all days have passed (study window over)
            if scheduled_day is not None:
                if scheduled_day < 0:
                    continue   # not yet started — don't show in Today
                if scheduled_day >= len(chunks):
                    scheduled_day = len(chunks) - 1   # clamp to last chunk if overdue

            items.append({
                "type":          "study",
                "id":            task["id"],
                "title":         task["title"],
                "unit":          task.get("unit", "UNKNOWN"),
                "daysUntil":     task.get("daysUntil"),
                "critical":      task.get("critical", False),
                "topicChunks":   chunks,
                "scheduledDay":  scheduled_day,        # date-based chunk index for Today
                "startDate":     task.get("startDate"),
                "estimatedDays": task.get("estimatedDays"),
                "filePath":      task.get("filePath"),
                "allChunks":     task.get("allChunks", []),
            })

    # ── 4. Carry-overs from yesterday's reflection ───────────────────────────
    try:
        reflection = db.get_planner_reflection(yesterday)
        if reflection and reflection.get("incomplete"):
            for i, item in enumerate(reflection["incomplete"]):
                items.append({
                    "type":      "carryover",
                    "id":        f"carryover-today-{i}",
                    "title":     item.get("topic", "Unfinished task"),
                    "unit":      item.get("unit", "UNKNOWN"),
                    "note":      item.get("note", ""),
                    "daysUntil": None,
                    "critical":  False,
                })
    except Exception:
        pass

    # ── 5. Daily focus topics (from committed session focus, all units) ──────
    try:
        focus_rows = db.get_daily_focus(today_date.isoformat())
        for f in focus_rows:
            items.append({
                "type":        "focus",
                "id":          f"focus-{f['minor_topic_id']}-{f['unit_id']}",
                "topicId":     f["minor_topic_id"],
                "topicName":   f["topic_name"],
                "outcomeName": f["outcome_name"],
                "subjectName": f["subject_name"],
                "unitName":    f["unit_name"],
                "unitKey":     f["unit_key"],
                "unit":        f["unit_key"] or "UNKNOWN",
                "unitId":      f["unit_id"],
                "accuracy":    f["accuracy"],
                "checked_off": bool(f["checked_off"]),
                "daysUntil":   None,
                "critical":    False,
            })
    except Exception:
        pass

    # ── Sort: critical first, then by type priority, then daysUntil ─────────
    type_order = {"subtask": 0, "carryover": 1, "focus": 2, "study": 3}
    items.sort(key=lambda x: (
        0 if x.get("critical") else 1,
        type_order.get(x["type"], 9),
        x.get("daysUntil") if x.get("daysUntil") is not None else 999,
        x.get("order", 0),
    ))

    return {"date": today_date.isoformat(), "items": items}


@router.post("/api/today/review/{topic_id}/done", status_code=204)
def mark_review_done(topic_id: int):
    """Record review and compute next interval via spaced repetition using quiz accuracy."""
    from datetime import timedelta
    log     = _load_review_log()
    today   = dt_date.today()
    key     = str(topic_id)
    entry   = log.get(key, {}) if isinstance(log.get(key), dict) else {}

    # Look up current quiz accuracy for this topic
    try:
        all_topics = db.get_all_minor_topics()
        topic_row  = next((t for t in all_topics if t["id"] == topic_id), None)
        # get_all_minor_topics doesn't include question stats; query directly
        conn = __import__("database").get_conn()
        row  = conn.execute("""
            SELECT COUNT(q.id) AS total,
                   SUM(CASE WHEN q.correct_answer = q.user_answer THEN 1 ELSE 0 END) AS correct
            FROM minor_topics mt
            LEFT JOIN questions q ON q.minor_topic_id = mt.id
            WHERE mt.id = ?
        """, (topic_id,)).fetchone()
        conn.close()
        total   = row["total"]   or 0
        correct = row["correct"] or 0
        accuracy = (correct / total) if total > 0 else None
    except Exception:
        accuracy = None

    # Compute next interval using spaced repetition
    current_interval = entry.get("interval", 1)
    if accuracy is None:
        next_interval = current_interval  # no data — keep same interval
    elif accuracy >= 0.8:
        next_interval = min(round(current_interval * 2.5), 30)
    elif accuracy >= 0.5:
        next_interval = min(round(current_interval * 1.5), 14)
    else:
        next_interval = 1  # reset — still struggling

    next_review = (today + timedelta(days=next_interval)).isoformat()
    log[key] = {
        "lastReviewed": today.isoformat(),
        "interval":     next_interval,
        "nextReview":   next_review,
        "accuracy":     round(accuracy, 2) if accuracy is not None else None,
    }
    _save_review_log(log)



