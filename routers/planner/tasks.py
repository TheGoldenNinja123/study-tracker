"""Planner task editing (delete/patch/topic removal) and assessment deadline
breakdowns (manual + AI-generated from the assessment PDF)."""

import json
import re
from pathlib import Path
from typing import Optional

import anthropic
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

import database as db
from routers.planner.storage import (
    _build_topic_chunks,
    _load_breakdowns,
    _load_deleted_ids,
    _PLANNER_JSON,
    _save_breakdowns,
    _save_deleted_ids,
)
from routers.quiz.shared import _file_content_block

router = APIRouter()


class TaskPatchIn(BaseModel):
    title:         Optional[str] = None
    description:   Optional[str] = None
    estimatedDays: Optional[int] = None


@router.delete("/api/planner/task/{task_id}", status_code=204)
def delete_planner_task(task_id: str):
    if not _PLANNER_JSON.exists():
        raise HTTPException(status_code=404, detail="No plan found")
    data  = json.loads(_PLANNER_JSON.read_text())
    data["tasks"] = [t for t in data.get("tasks", []) if t.get("id") != task_id]
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))
    # Persist so re-runs of generate.js don't restore this task
    ids = _load_deleted_ids()
    ids.add(task_id)
    _save_deleted_ids(ids)


@router.delete("/api/planner/task/{task_id}/permanent", status_code=204)
def permanently_delete_planner_task(task_id: str):
    """Delete the task and remove its PDF file from disk."""
    if not _PLANNER_JSON.exists():
        raise HTTPException(status_code=404, detail="No plan found")
    data = json.loads(_PLANNER_JSON.read_text())
    task = next((t for t in data.get("tasks", []) if t.get("id") == task_id), None)

    # Delete the PDF file from disk if we can find it
    if task and task.get("filePath"):
        pdf_path = Path(task["filePath"])
        if pdf_path.exists():
            pdf_path.unlink()

    data["tasks"] = [t for t in data.get("tasks", []) if t.get("id") != task_id]
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))
    ids = _load_deleted_ids()
    ids.add(task_id)
    _save_deleted_ids(ids)


@router.patch("/api/planner/task/{task_id}", status_code=204)
def patch_planner_task(task_id: str, body: TaskPatchIn):
    if not _PLANNER_JSON.exists():
        raise HTTPException(status_code=404, detail="No plan found")
    data  = json.loads(_PLANNER_JSON.read_text())
    found = False
    for task in data.get("tasks", []):
        if task.get("id") == task_id:
            if body.title         is not None: task["title"]         = body.title
            if body.description   is not None: task["description"]   = body.description
            if body.estimatedDays is not None: task["estimatedDays"] = body.estimatedDays
            found = True
            break
    if not found:
        raise HTTPException(status_code=404, detail="Task not found")
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))


@router.delete("/api/planner/task/{task_id}/topic", status_code=204)
def remove_planner_topic(task_id: str, topic_name: str = Query(...)):
    """Remove a single minor topic from a task, update its sidecar, and delete from DB."""
    if not _PLANNER_JSON.exists():
        raise HTTPException(status_code=404, detail="No plan found")
    data = json.loads(_PLANNER_JSON.read_text())
    topic_id_to_delete = None
    for task in data.get("tasks", []):
        if task.get("id") != task_id:
            continue
        # Find the topic ID before removing
        for m in task.get("matchedTopics", []):
            if m.get("topicName") == topic_name:
                topic_id_to_delete = m.get("topicId")
                break
        task["matchedTopics"] = [m for m in task.get("matchedTopics", [])
                                 if m.get("topicName") != topic_name]
        task["topicChunks"] = _build_topic_chunks(task["matchedTopics"], task.get("estimatedDays"))
        # Persist removal in sidecar so generate.js re-runs don't restore it
        fp = task.get("filePath")
        if fp:
            meta_path = Path(fp[:-4] + ".meta.json")
            if meta_path.exists():
                try:
                    sc = json.loads(meta_path.read_text())
                    sc["matchedTopics"] = [m for m in sc.get("matchedTopics", [])
                                          if m.get("topicName") != topic_name]
                    meta_path.write_text(json.dumps(sc, indent=2))
                except Exception:
                    pass
        break
    _PLANNER_JSON.write_text(json.dumps(data, indent=2))
    # Delete from DB so future PDF uploads don't re-match this topic
    if topic_id_to_delete is not None:
        try:
            db.delete_minor_topic(topic_id_to_delete)
        except Exception:
            pass


# ── Assessment breakdown endpoints ────────────────────────────────────────────

class BreakdownSubtask(BaseModel):
    id:          str
    title:       str
    description: Optional[str] = ""
    dueDate:     Optional[str] = None
    completed:   bool = False
    order:       int  = 0

class BreakdownIn(BaseModel):
    description: str
    draftBy:     str
    reviewDays:  int
    subtasks:    list[BreakdownSubtask]

@router.post("/api/planner/deadline/{task_id}/breakdown", status_code=204)
def save_breakdown(task_id: str, body: BreakdownIn):
    bds = _load_breakdowns()
    bds[task_id] = {
        "taskId":      task_id,
        "description": body.description,
        "draftBy":     body.draftBy,
        "reviewDays":  body.reviewDays,
        "subtasks":    [s.model_dump() for s in body.subtasks],
    }
    _save_breakdowns(bds)

@router.get("/api/planner/deadline/{task_id}/breakdown")
def get_breakdown(task_id: str):
    bds = _load_breakdowns()
    if task_id not in bds:
        raise HTTPException(status_code=404, detail="No breakdown found")
    return bds[task_id]

@router.delete("/api/planner/deadline/{task_id}/breakdown", status_code=204)
def delete_breakdown(task_id: str):
    bds = _load_breakdowns()
    bds.pop(task_id, None)
    _save_breakdowns(bds)

@router.post("/api/planner/deadline/{task_id}/breakdown/generate")
async def generate_breakdown_from_pdf(
    task_id:     str,
    file:        UploadFile = File(...),
    draft_by:    str = Form(...),
    review_days: int = Form(2),
):
    """Upload an assessment PDF and auto-generate to-dos from its own structure."""
    from datetime import date as _date

    # Resolve task metadata from today.json
    task = None
    if _PLANNER_JSON.exists():
        raw = json.loads(_PLANNER_JSON.read_text())
        task = next((t for t in raw.get("tasks", []) if t["id"] == task_id), None)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found in today's plan")

    title     = task.get("title", "Assessment")
    unit      = task.get("unit", "")
    due_date  = (task.get("dueDate") or "unknown")[:10]
    days_left = task.get("daysUntil", "unknown")
    today     = _date.today().isoformat()

    file_bytes = await file.read()

    prompt = (
        f"You are helping a student break down an assessment into a day-by-day action plan.\n\n"
        f"ASSESSMENT: {title}\n"
        f"UNIT: {unit}\n"
        f"DUE DATE: {due_date} ({days_left} days from today, {today})\n"
        f"DRAFT COMPLETE BY: {draft_by}\n"
        f"REVIEW/EDITING DAYS: {review_days}\n\n"
        f"The assessment document is attached. Your job is to extract the actual required components "
        f"directly from it — not to invent or paraphrase tasks.\n\n"
        f"Rules:\n"
        f"- Each to-do title MUST come verbatim (or near-verbatim) from the document: use the "
        f"assessment's own headings, sections, required components, and criteria exactly as written. "
        f"Do not rename, reframe, or summarise them.\n"
        f"- If the document says \"Section 1: Identify two body systems and explain their interaction\", "
        f"the title must be that — not \"Research body systems\".\n"
        f"- Only add generic preparation tasks (e.g. \"Review feedback\", \"Final proofread\") if the "
        f"document contains no explicit structure to extract. Prefer document content always.\n"
        f"- Assign each task a due date between today ({today}) and the draft-complete date ({draft_by}), "
        f"sequenced logically so earlier sections are due earlier.\n"
        f"- After the draft-complete date, add review/editing tasks spaced across the {review_days} "
        f"review day(s) before the final due date ({due_date}).\n\n"
        f"Return ONLY a JSON array with this exact shape — no explanation, no markdown:\n"
        f"[\n"
        f"  {{\n"
        f"    \"title\": \"exact wording from the assessment document\",\n"
        f"    \"description\": \"1-2 sentences clarifying what this section requires, quoting the document where helpful\",\n"
        f"    \"dueDate\": \"YYYY-MM-DD\"\n"
        f"  }}\n"
        f"]"
    )

    client  = anthropic.Anthropic()
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        messages=[{
            "role": "user",
            "content": [
                _file_content_block(file_bytes, file.filename or "assessment.pdf"),
                {"type": "text", "text": prompt},
            ],
        }],
    )

    raw_text = message.content[0].text.strip()
    try:
        subtasks_raw = json.loads(raw_text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", raw_text, re.DOTALL)
        if not m:
            raise HTTPException(status_code=500, detail="Could not parse to-dos from Claude response.")
        subtasks_raw = json.loads(m.group())

    if not isinstance(subtasks_raw, list):
        raise HTTPException(status_code=500, detail="Unexpected response format from Claude.")

    subtasks = [
        {
            "id":          f"sub-{task_id}-{i}",
            "title":       s.get("title", f"Task {i + 1}"),
            "description": s.get("description", ""),
            "dueDate":     s.get("dueDate"),
            "completed":   False,
            "order":       i,
        }
        for i, s in enumerate(subtasks_raw)
        if isinstance(s, dict)
    ]

    bds = _load_breakdowns()
    bds[task_id] = {
        "taskId":      task_id,
        "description": f"Generated from {file.filename}",
        "draftBy":     draft_by,
        "reviewDays":  review_days,
        "subtasks":    subtasks,
    }
    _save_breakdowns(bds)

    return {"subtasks": subtasks}

@router.patch("/api/planner/subtask/{subtask_id}", status_code=204)
def toggle_subtask(subtask_id: str, completed: bool = Query(...)):
    bds = _load_breakdowns()
    for bd in bds.values():
        for sub in bd.get("subtasks", []):
            if sub["id"] == subtask_id:
                sub["completed"] = completed
                _save_breakdowns(bds)
                return
    raise HTTPException(status_code=404, detail="Subtask not found")
