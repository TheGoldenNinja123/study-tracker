"""Lecture PDF uploads into the planner: heading extraction + topic matching,
sidecar metadata, task injection into today.json, and tracker context."""

import base64
import json
import re
from datetime import date as dt_date
from typing import Optional

import anthropic
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

import database as db
from routers.planner.storage import (
    _apply_deleted_filter,
    _build_topic_chunks,
    _filter_headings,
    _get_unit_folders,
    _inject_task_into_planner,
    _load_deleted_ids,
    _match_headings_to_topics,
    _PLANNER_DIR,
    _save_deleted_ids,
)

router = APIRouter()

_HEADINGS_PROMPT = (
    "Extract all section headings and subheadings from this document. "
    "Exclude: the document title, course name, author names, and generic headings "
    "such as 'Learning Outcome', 'Learning Objectives', 'Overview', 'Introduction', "
    "'Summary', 'References', or 'Table of Contents'. "
    "Return them as a plain JSON array of strings in the order they appear. "
    "Include only the heading text — no page numbers, prefixes, or punctuation. "
    "Return ONLY the JSON array, nothing else."
)


def _extract_pdf_headings(contents: bytes) -> list:
    """Ask Claude for the heading list of a lecture PDF. Returns [] on parse failure."""
    pdf_data = base64.standard_b64encode(contents).decode("utf-8")
    client   = anthropic.Anthropic()
    msg      = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        messages=[{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64",
                "media_type": "application/pdf", "data": pdf_data}},
            {"type": "text", "text": _HEADINGS_PROMPT},
        ]}],
    )
    raw = msg.content[0].text.strip()
    try:
        headings = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        headings = json.loads(m.group()) if m else []
    return headings if isinstance(headings, list) else []


@router.post("/api/planner/extract-headings/{unit}/{filename}")
def extract_headings_for_existing(unit: str, filename: str):
    """Extract headings + match for a PDF that was uploaded without going through the modal."""
    import subprocess
    unit_folders = _get_unit_folders()
    folder = unit_folders.get(unit.upper())
    if not folder:
        raise HTTPException(status_code=400, detail=f"Unknown unit: {unit}")

    pdf_path = folder / filename
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF not found")

    contents = pdf_path.read_bytes()
    headings, matched, unmatched = [], [], []
    try:
        headings = _extract_pdf_headings(contents)
        headings = _filter_headings([h for h in headings if isinstance(h, str)])
        matched, unmatched = _match_headings_to_topics(headings, unit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Update sidecar
    meta_path = folder / (filename[:-4] + ".meta.json")
    existing  = {}
    if meta_path.exists():
        try:
            existing = json.loads(meta_path.read_text())
        except Exception:
            pass
    existing.update({"headings": headings, "matchedTopics": matched, "unmatchedHeadings": unmatched})
    meta_path.write_text(json.dumps(existing, indent=2))

    # Regenerate today.json, then re-apply any deletions made this session
    try:
        subprocess.run(
            ["node", str(_PLANNER_DIR / "planner" / "generate.js")],
            cwd=str(_PLANNER_DIR),
            timeout=60, capture_output=True,
        )
    except Exception:
        pass
    _apply_deleted_filter()

    return {"headings": headings, "matchedTopics": matched, "unmatchedHeadings": unmatched}


@router.post("/api/planner/upload-pdf")
async def upload_planner_pdf(
    file: UploadFile = File(...),
    unit: str        = Form(...),
    week: int        = Form(...),
    major: str       = Form(...),
    minor: str       = Form(...),
    estimated_days: Optional[int] = Form(None),
    start_when: str  = Form("tomorrow"),
):
    unit_folders = _get_unit_folders()
    folder = unit_folders.get(unit.upper())
    if not folder:
        raise HTTPException(status_code=400, detail=f"Unknown unit: {unit}")

    folder.mkdir(parents=True, exist_ok=True)

    major_slug = re.sub(r"[^a-z0-9]", "", major.lower().replace(" ", ""))
    minor_slug = re.sub(r"[^a-z0-9]", "", minor.lower().replace(" ", ""))
    filename   = f"{unit.upper()}_week{week}_{major_slug}_{minor_slug}.pdf"
    dest       = folder / filename

    # Ensure the freshly-uploaded PDF's task is never suppressed by the deleted list
    uploaded_slug = re.sub(r"[^a-z0-9-]", "-", f"{unit.lower()}-week{week}-{minor_slug}")
    uploaded_task_id = f"lecture-{uploaded_slug}"
    _deleted = _load_deleted_ids()
    if uploaded_task_id in _deleted:
        _deleted.discard(uploaded_task_id)
        _save_deleted_ids(_deleted)

    contents = await file.read()
    dest.write_bytes(contents)

    # Extract headings via Claude, then match against tracker minor topics
    headings, matched, unmatched = [], [], []
    try:
        headings = _extract_pdf_headings(contents)
        headings = [h for h in headings if isinstance(h, str) and h.strip()]
        matched, unmatched = _match_headings_to_topics(headings, unit, major=major, minor=minor)
    except Exception:
        pass  # Heading extraction is best-effort; don't block the upload

    # Save sidecar — startDate controlled by start_when ("now" or "tomorrow")
    from datetime import timedelta
    start_date = dt_date.today().isoformat() if start_when == "now" else (dt_date.today() + timedelta(days=1)).isoformat()
    meta = {
        "estimatedDays":     estimated_days,
        "createdDate":       dt_date.today().isoformat(),
        "startDate":         start_date,
        "headings":          headings,
        "matchedTopics":     matched,
        "unmatchedHeadings": unmatched,
    }
    (folder / (filename[:-4] + ".meta.json")).write_text(json.dumps(meta, indent=2))

    # Inject task directly into today.json (generate.js is unreliable)
    topic_chunks = _build_topic_chunks(matched, estimated_days)
    task_obj = {
        "id":            uploaded_task_id,
        "type":          "lecture",
        "unit":          unit.upper(),
        "title":         f"Study: {minor}",
        "description":   f"Week {week} — {major}",
        "difficulty":    3,
        "estimatedDays": estimated_days,
        "createdDate":   dt_date.today().isoformat(),
        "startDate":     start_date,
        "headings":      headings,
        "matchedTopics": matched,
        "topicChunks":   topic_chunks,
        "allChunks":     topic_chunks,
        "chunk":         0,
        "filePath":      str(dest),
        "majorTopic":    major,
        "minorTopic":    minor,
        "week":          week,
    }
    _inject_task_into_planner(task_obj)
    _apply_deleted_filter()

    return {
        "filename":          filename,
        "headings":          headings,
        "matchedTopics":     matched,
        "unmatchedHeadings": unmatched,
    }


@router.get("/api/planner/tracker-context")
def get_planner_tracker_context():
    """Returns weak outcomes and due-for-review items as supplementary context."""
    try:
        focus   = db.get_focus_planner_data()
        review  = db.get_due_for_review()
    except Exception:
        return {"weak_outcomes": [], "due_for_review": []}
    return {
        "weak_outcomes":  [o for o in focus if o["priority"] in ("critical", "quiz", "confidence")],
        "due_for_review": review,
    }
