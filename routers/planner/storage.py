"""Planner file-system storage: path constants and JSON load/save helpers for
the study-planner directory (units, groups, today.json, review log, breakdowns,
deleted-task tracking) plus heading filtering shared with minor-topic extraction."""

import json
import math
import os
import re
from datetime import date as dt_date
from pathlib import Path

import database as db

_PLANNER_DIR = Path(os.environ.get(
    "STUDY_PLANNER_DIR",
    Path.home() / "Desktop" / "study-system" / "study-planner"
))

# Path to the JSON file written by node planner/generate.js
_PLANNER_JSON = Path(os.environ.get(
    "PLANNER_OUTPUT_DIR",
    _PLANNER_DIR / "output"
)) / "today.json"

# Tracks task IDs deleted during this plan day so generate.js re-runs don't restore them
_DELETED_JSON = _PLANNER_JSON.parent / "deleted_tasks.json"

# Assessment breakdowns keyed by deadline task ID
_BREAKDOWNS_JSON = _PLANNER_JSON.parent / "breakdowns.json"
_CRITICAL_DAYS   = 3

# Tracks last-reviewed date per minor topic id
_REVIEW_LOG_JSON = _PLANNER_JSON.parent / "review_log.json"

_GROUPS_JSON = _PLANNER_JSON.parent / "groups.json"


def _load_review_log() -> dict:
    if not _REVIEW_LOG_JSON.exists():
        return {}
    try:
        return json.loads(_REVIEW_LOG_JSON.read_text())
    except Exception:
        return {}

def _save_review_log(data: dict):
    _REVIEW_LOG_JSON.write_text(json.dumps(data, indent=2))

def _record_review_done(topic_id: int):
    """Shared helper: update spaced-repetition review log for a minor topic."""
    from datetime import timedelta
    log     = _load_review_log()
    today   = dt_date.today()
    key     = str(topic_id)
    entry   = log.get(key, {}) if isinstance(log.get(key), dict) else {}

    try:
        conn = db.get_conn()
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

    current_interval = entry.get("interval", 1)
    if accuracy is None:
        next_interval = current_interval
    elif accuracy >= 0.8:
        next_interval = min(round(current_interval * 2.5), 30)
    elif accuracy >= 0.5:
        next_interval = min(round(current_interval * 1.5), 14)
    else:
        next_interval = 1

    next_review = (today + timedelta(days=next_interval)).isoformat()
    log[key] = {
        "lastReviewed": today.isoformat(),
        "interval":     next_interval,
        "nextReview":   next_review,
        "accuracy":     round(accuracy, 2) if accuracy is not None else None,
    }
    _save_review_log(log)


def _load_breakdowns() -> dict:
    if not _BREAKDOWNS_JSON.exists():
        return {}
    try:
        return json.loads(_BREAKDOWNS_JSON.read_text())
    except Exception:
        return {}

def _save_breakdowns(data: dict):
    _BREAKDOWNS_JSON.write_text(json.dumps(data, indent=2))

# ── Unit management ────────────────────────────────────────────────────────────

_UNITS_JSON = _PLANNER_DIR / "units.json"

_DEFAULT_UNITS = [
    {"key": "MHHS1003", "label": "MHHS1003 — Health & Human Sciences", "folder": "MHHS1003"},
    {"key": "ANATOMY",  "label": "Anatomy & Biology",                   "folder": "anatomy"},
]


def _load_units() -> list:
    if not _UNITS_JSON.exists():
        _save_units(list(_DEFAULT_UNITS))
        return list(_DEFAULT_UNITS)
    try:
        return json.loads(_UNITS_JSON.read_text())
    except Exception:
        return list(_DEFAULT_UNITS)


def _save_units(units: list):
    _UNITS_JSON.parent.mkdir(parents=True, exist_ok=True)
    _UNITS_JSON.write_text(json.dumps(units, indent=2))
    _sync_config_js(units)


def _sync_config_js(units: list):
    """Rewrite the UNITS block in config.js so generate.js picks up new units."""
    config_path = _PLANNER_DIR / "planner" / "config.js"
    if not config_path.exists():
        return
    try:
        content = config_path.read_text()
        lines = ["export const UNITS = {"]
        for u in units:
            folder = _PLANNER_DIR / "lectures" / u['folder']
            lines += [
                f"  {u['key']}: {{",
                f"    folder: '{folder}',",
                f"    type: 'comprehension-heavy',",
                f"  }},",
            ]
        lines.append("};")
        units_block = "\n".join(lines)
        new_content = re.sub(
            r"export const UNITS\s*=\s*\{.*?\};",
            units_block,
            content,
            flags=re.DOTALL,
        )
        config_path.write_text(new_content)
    except Exception:
        pass


def _get_unit_folders() -> dict:
    return {
        u["key"]: _PLANNER_DIR / "lectures" / u["folder"]
        for u in _load_units()
    }


def _load_deleted_ids() -> set:
    """Return the set of task IDs deleted today. Expired entries (wrong date) are ignored."""
    today = dt_date.today().isoformat()
    if not _DELETED_JSON.exists():
        return set()
    try:
        data = json.loads(_DELETED_JSON.read_text())
        if data.get("date") != today:
            return set()
        return set(data.get("ids", []))
    except Exception:
        return set()


def _save_deleted_ids(ids: set):
    _DELETED_JSON.parent.mkdir(parents=True, exist_ok=True)
    _DELETED_JSON.write_text(json.dumps({"date": dt_date.today().isoformat(), "ids": list(ids)}))


def _apply_deleted_filter():
    """Remove any previously-deleted task IDs from today.json after a regeneration."""
    deleted = _load_deleted_ids()
    if not deleted or not _PLANNER_JSON.exists():
        return
    data = json.loads(_PLANNER_JSON.read_text())
    data["tasks"] = [t for t in data.get("tasks", []) if t.get("id") not in deleted]
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))


def _load_groups() -> list:
    if not _GROUPS_JSON.exists():
        return []
    try:
        return json.loads(_GROUPS_JSON.read_text())
    except Exception:
        return []


def _save_groups(groups: list):
    _GROUPS_JSON.parent.mkdir(parents=True, exist_ok=True)
    _GROUPS_JSON.write_text(json.dumps(groups, indent=2))


# ── Task shaping (shared by tasks, uploads, and today routers) ─────────────────

def _build_topic_chunks(matched_topics: list, estimated_days) -> list:
    if not matched_topics:
        return []
    days = estimated_days or len(matched_topics)
    chunks = []
    if len(matched_topics) <= days:
        for i, t in enumerate(matched_topics):
            src = t.get("sourceLabel")
            chunks.append({
                "index":    i,
                "dayLabel": f"Day {i + 1}",
                "topics":   [t["topicName"]],
                "topicIds": [t["topicId"]] if t.get("topicId") else [],
                "sources":  [src] if src else [],
            })
    else:
        per_day = math.ceil(len(matched_topics) / days)
        for d in range(days):
            sl = matched_topics[d * per_day:(d + 1) * per_day]
            if sl:
                seen_srcs = list(dict.fromkeys(t["sourceLabel"] for t in sl if t.get("sourceLabel")))
                chunks.append({
                    "index":    d,
                    "dayLabel": f"Day {d + 1}",
                    "topics":   [t["topicName"] for t in sl],
                    "topicIds": [t["topicId"] for t in sl if t.get("topicId")],
                    "sources":  seen_srcs,
                })
    return chunks


def _match_headings_to_topics(headings, unit_key, major=None, minor=None):
    """Cross-reference PDF headings against tracker minor topics.

    If `minor` is provided (e.g. 'male reproductive system') it is used as the
    tightest subject filter.  If only `major` is provided it is used instead.
    This prevents ambiguous headings like 'Structures' from matching topics in a
    sibling subject (e.g. matching Female Reproductive when uploading Male).
    """
    all_topics = db.get_all_minor_topics()

    def norm(s):
        return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()

    # Exclude minor topics whose name is identical to their parent outcome name
    minor_topics = [mt for mt in all_topics if norm(mt["name"]) != norm(mt["outcome_name"])]

    # Apply the tightest available subject filter (minor > major)
    for hint in (minor, major):
        if not hint:
            continue
        hint_norm = norm(hint)
        subject_filtered = [mt for mt in minor_topics
                            if hint_norm in norm(mt["subject_name"])
                            or norm(mt["subject_name"]) in hint_norm]
        if subject_filtered:
            minor_topics = subject_filtered
            break  # narrowest filter that returned results wins

    matched, unmatched = [], []
    for heading in headings:
        nh = norm(heading)
        hit = next((mt for mt in minor_topics if norm(mt["name"]) == nh), None)
        if hit:
            matched.append({
                "heading":     heading,
                "topicName":   hit["name"],
                "topicId":     hit["id"],
                "outcomeName": hit["outcome_name"],
                "subjectName": hit["subject_name"],
            })
        else:
            unmatched.append(heading)

    return matched, unmatched


def _inject_task_into_planner(task: dict):
    """Insert or replace a task in today.json, creating the file if needed."""
    today = dt_date.today().isoformat()
    if _PLANNER_JSON.exists():
        try:
            data = json.loads(_PLANNER_JSON.read_text())
        except Exception:
            data = {}
    else:
        data = {}
    if not isinstance(data.get("tasks"), list):
        data["tasks"] = []
    data.setdefault("date", today)
    data.setdefault("generated_at", today)
    task_id = task["id"]
    data["tasks"] = [t for t in data["tasks"] if t.get("id") != task_id]
    data["tasks"].append(task)
    _PLANNER_JSON.parent.mkdir(parents=True, exist_ok=True)
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))


# ── Heading filtering (shared with minor-topic PDF extraction) ─────────────────

_HEADING_SKIP_PATTERNS = re.compile(
    r"^(learning outcomes?|objectives?|overview|introduction|summary|references?|"
    r"bibliography|contents?|table of contents?|acknowledgements?|appendix|glossary)$",
    re.IGNORECASE,
)

def _filter_headings(headings: list[str]) -> list[str]:
    """Remove document-level generic headings that aren't useful minor topics."""
    out = []
    for h in headings:
        stripped = h.strip()
        if not stripped:
            continue
        if _HEADING_SKIP_PATTERNS.match(stripped):
            continue
        out.append(stripped)
    return out
