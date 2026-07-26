"""Obsidian vault integration (Ascension Vault).

Read: browse vault markdown notes and attach them as notebook quiz sources
(markdown is already text — no AI extraction needed).
Write: export a daily study log note into the vault.
"""

import os
from datetime import date as dt_date
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db

router = APIRouter()

VAULT_DIR = Path(os.environ.get(
    "OBSIDIAN_VAULT_DIR",
    Path.home() / "Library" / "Mobile Documents" / "iCloud~md~obsidian"
    / "Documents" / "Ascension Vault"
))

STUDY_LOG_DIR = "University/Study Log"

# Notebook quiz sources may only come from "Lecture notes" folders.
LECTURE_FOLDER = "lecture notes"


def _in_lecture_notes(p: Path) -> bool:
    return any(part.lower() == LECTURE_FOLDER for part in p.relative_to(VAULT_DIR).parts)


def _vault_path(rel: str) -> Path:
    """Resolve a vault-relative path, rejecting traversal outside the vault."""
    p = (VAULT_DIR / rel).resolve()
    if not p.is_relative_to(VAULT_DIR.resolve()):
        raise HTTPException(status_code=400, detail="Path escapes the vault.")
    return p


@router.get("/api/obsidian/status")
def vault_status():
    return {"connected": VAULT_DIR.is_dir(), "vault": VAULT_DIR.name}


@router.get("/api/obsidian/notes")
def list_notes(folder: str = "", q: str = ""):
    """Markdown notes available as quiz sources — restricted to notes inside a
    "Lecture notes" folder (optionally under `folder`, filtered by `q`)."""
    if not VAULT_DIR.is_dir():
        raise HTTPException(status_code=503, detail=f"Vault not found at {VAULT_DIR}")
    root = _vault_path(folder) if folder else VAULT_DIR
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found in vault.")
    needle = q.strip().lower()
    notes = []
    for p in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in p.parts):
            continue  # skip .obsidian, .claude-flow, etc.
        if not _in_lecture_notes(p):
            continue
        rel = p.relative_to(VAULT_DIR).as_posix()
        if needle and needle not in rel.lower():
            continue
        # label the note with its unit folder (the parent of "Lecture notes")
        parts = p.relative_to(VAULT_DIR).parts
        idx = next(i for i, part in enumerate(parts) if part.lower() == LECTURE_FOLDER)
        unit_label = parts[idx - 1] if idx > 0 else ""
        notes.append({
            "path":     rel,
            "name":     p.stem,
            "folder":   unit_label,
            "modified": int(p.stat().st_mtime),
            "size":     p.stat().st_size,
        })
    notes.sort(key=lambda n: -n["modified"])
    return notes[:500]


class AttachNoteIn(BaseModel):
    notebook_id: int
    path: str            # vault-relative path to a .md note


@router.post("/api/obsidian/attach", status_code=201)
def attach_note(body: AttachNoteIn):
    """Attach a vault note to a notebook as a quiz source. The note's markdown
    becomes the source's extracted_text directly."""
    p = _vault_path(body.path)
    if not (p.is_file() and p.suffix == ".md"):
        raise HTTPException(status_code=404, detail="Note not found.")
    if not _in_lecture_notes(p):
        raise HTTPException(status_code=403,
                            detail="Only notes inside a 'Lecture notes' folder can be attached.")
    text = p.read_text(errors="replace").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Note is empty.")
    source_id = db.add_notebook_source(
        body.notebook_id, None, p.name, None, f"Obsidian: {p.stem}")
    db.update_source_text(source_id, text)
    return {"id": source_id, "chars": len(text)}


# ── Daily study log export ────────────────────────────────────────────────────

class StudyLogIn(BaseModel):
    date: Optional[str] = None   # YYYY-MM-DD; defaults to today


def _fmt_secs(seconds):
    seconds = int(seconds or 0)
    h, m = seconds // 3600, (seconds % 3600) // 60
    if h and m: return f"{h}h {m}m"
    if h:       return f"{h}h"
    return f"{m}m"


def _build_study_log(day: str) -> str:
    activity   = db.get_activity_calendar(day, day).get(day, {})
    summary    = db.get_activity_summary()
    sessions   = [s for s in db.get_notebook_quiz_sessions()
                  if (s.get("created_at") or "").startswith(day)]
    focus      = [f for f in db.get_daily_focus(day) if f.get("focus_date") == day]
    reflection = db.get_planner_reflection(day)

    lines = [
        "---",
        f"date: {day}",
        "type: study-log",
        "tags: [study-log, mhhs]",
        "---",
        "",
        f"# Study Log — {day}",
        "",
        "## Activity",
        f"- Questions answered: **{activity.get('questions', 0)}**",
        f"- Time in tracker: **{_fmt_secs(activity.get('seconds', 0))}**",
        f"- Streak: **{summary.get('streak', 0)} days**",
        "",
    ]

    if sessions:
        lines += ["## Quizzes", "", "| Quiz | Notebook | Score | Accuracy |", "|---|---|---|---|"]
        for s in sessions:
            acc = f"{s['accuracy']}%" if s.get("accuracy") is not None else "—"
            lines.append(f"| {s['session_name']} | {s.get('notebook_name') or '—'} "
                         f"| {s['correct']}/{s['total']} | {acc} |")
        total_q  = sum(s["total"] for s in sessions)
        total_c  = sum(s["correct"] for s in sessions)
        day_acc  = round(total_c / total_q * 100, 1) if total_q else None
        lines += ["", f"**Day total:** {total_c}/{total_q}"
                      + (f" ({day_acc}%)" if day_acc is not None else ""), ""]

    if focus:
        lines += ["## Focus topics", ""]
        for f in focus:
            box = "x" if f.get("checked_off") else " "
            lines.append(f"- [{box}] {f['topic_name']} — {f.get('subject_name', '')}")
        lines.append("")

    if reflection:
        lines += ["## Reflection", ""]
        if reflection.get("energy") is not None:
            lines.append(f"- Energy: {reflection['energy']}/5")
        for key, label in [("what_clicked", "What clicked"),
                           ("confusion", "Confusion"),
                           ("tomorrow_focus", "Tomorrow's focus")]:
            if reflection.get(key):
                lines.append(f"- **{label}:** {reflection[key]}")
        lines.append("")

    lines.append("*Generated by Study Tracker*")
    return "\n".join(lines)


@router.post("/api/obsidian/study-log")
def export_study_log(body: StudyLogIn):
    if not VAULT_DIR.is_dir():
        raise HTTPException(status_code=503, detail=f"Vault not found at {VAULT_DIR}")
    day = body.date or dt_date.today().isoformat()
    content = _build_study_log(day)
    out_dir = _vault_path(STUDY_LOG_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{day}.md"
    out_path.write_text(content)
    return {"path": out_path.relative_to(VAULT_DIR).as_posix(), "chars": len(content)}

# ── Markdown-native study inputs (no PDF, no AI extraction) ───────────────────
# Heading extraction from markdown is a regex, not a model call.

import re as _re
from datetime import date as _dt_date

from routers.minor_topics import _designate_headings
from routers.planner.storage import (
    _apply_deleted_filter,
    _build_topic_chunks,
    _filter_headings,
    _inject_task_into_planner,
    _match_headings_to_topics,
)


def _extract_md_headings(text: str, note_name: str = "") -> list:
    """Headings from a markdown note. Handles both real markdown (#/##/###)
    and PDF-converted notes where a heading is a short standalone line
    surrounded by blank lines (same heuristic as the quiz source filter)."""
    # strip frontmatter
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]

    lines = text.split("\n")
    heads = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            h = s.lstrip("#").strip()
            if h:
                heads.append(h)
            continue
        # paragraph-isolated short line = heading in PDF-converted notes
        if len(s) > 80 or s[-1] in ".!?,:;)" or not any(c.isalpha() for c in s):
            continue
        if s.startswith(("-", "*", "•", "[", "http", ">", "|")):
            continue
        if s[0].isdigit() and "." in s[:4]:
            continue
        prev_blank = (i == 0) or (lines[i - 1].strip() == "")
        next_blank = (i == len(lines) - 1) or (lines[i + 1].strip() == "")
        if prev_blank and next_blank:
            heads.append(s)

    heads = [_re.sub(r"[*`\[\]]", "", h).strip() for h in heads]

    # drop the university byline and the note's own title
    def _norm(x):
        return _re.sub(r"[^a-z0-9 ]", "", x.lower()).strip()
    name_norm = _norm(_re.sub(r"\.md$", "", note_name))
    out, seen = [], set()
    for h in heads:
        n = _norm(h)
        if not n or n in seen:
            continue
        if "macquarie university" in n:
            continue
        if name_norm and (n in name_norm or name_norm in n):
            continue
        seen.add(n)
        out.append(h)
    return _filter_headings(out)


class NoteDesignateIn(BaseModel):
    path: str
    unit_id: int


@router.post("/api/obsidian/auto-designate")
def auto_designate_from_note(body: NoteDesignateIn):
    """Markdown version of minor-topic auto-designation: headings come from the
    note's # lines (free); only the heading→outcome matching uses a model call."""
    p = _vault_path(body.path)
    if not (p.is_file() and p.suffix == ".md"):
        raise HTTPException(status_code=404, detail="Note not found.")
    headings = _extract_md_headings(p.read_text(errors="replace"), p.name)
    return _designate_headings(headings, body.unit_id, p.name)


class NotePlannerTaskIn(BaseModel):
    path: str
    unit: str
    week: int
    major: str
    minor: str
    estimated_days: Optional[int] = None
    start_when: str = "tomorrow"


@router.post("/api/obsidian/planner-task")
def planner_task_from_note(body: NotePlannerTaskIn):
    """Markdown version of the planner PDF upload — entirely AI-free.
    Headings via regex, matched against tracker minor topics, injected as a
    study task into today.json. The note stays in the vault untouched
    (no filePath on the task, so permanent-delete can never unlink it)."""
    p = _vault_path(body.path)
    if not (p.is_file() and p.suffix == ".md"):
        raise HTTPException(status_code=404, detail="Note not found.")

    headings = _extract_md_headings(p.read_text(errors="replace"), p.name)
    matched, unmatched = _match_headings_to_topics(
        headings, body.unit, major=body.major, minor=body.minor)

    minor_slug = _re.sub(r"[^a-z0-9-]", "-", f"{body.unit.lower()}-week{body.week}-"
                         + _re.sub(r"[^a-z0-9]", "", body.minor.lower()))
    task_id = f"lecture-{minor_slug}"

    from datetime import timedelta
    today = _dt_date.today()
    start_date = today.isoformat() if body.start_when == "now" else (today + timedelta(days=1)).isoformat()
    topic_chunks = _build_topic_chunks(matched, body.estimated_days)
    _inject_task_into_planner({
        "id":            task_id,
        "type":          "lecture",
        "unit":          body.unit.upper(),
        "title":         f"Study: {body.minor}",
        "description":   f"Week {body.week} — {body.major}",
        "difficulty":    3,
        "estimatedDays": body.estimated_days,
        "createdDate":   today.isoformat(),
        "startDate":     start_date,
        "headings":      headings,
        "matchedTopics": matched,
        "topicChunks":   topic_chunks,
        "allChunks":     topic_chunks,
        "chunk":         0,
        "notePath":      body.path,     # vault provenance; deliberately NOT filePath
        "majorTopic":    body.major,
        "minorTopic":    body.minor,
        "week":          body.week,
    })
    _apply_deleted_filter()

    return {
        "filename":          p.name,
        "headings":          headings,
        "matchedTopics":     matched,
        "unmatchedHeadings": unmatched,
    }

