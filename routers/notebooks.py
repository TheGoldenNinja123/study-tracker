"""Notebook and source management: CRUD, topic tagging, and PDF text
extraction on upload (quiz generation lives in routers/quiz/)."""

import base64
from typing import Optional

import anthropic
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

import database as db
from routers.planner.storage import _get_unit_folders

router = APIRouter()

_PDF_EXTRACT_PROMPT = (
    "Extract the full content of this PDF into plain text. "
    "For all body text, headings, bullet points, and tables: transcribe them exactly. "
    "For every diagram, figure, chart, or image: write a [Figure: ...] description "
    "that captures all labels, axes, arrows, relationships, structures, and key values shown — "
    "enough that someone who cannot see the image could answer an exam question about it. "
    "For tables: include all row/column headers and cell values. "
    "Preserve document structure with newlines. Return plain text only."
)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Full-fidelity PDF → plain-text extraction via Claude (figures described)."""
    pdf_data = base64.standard_b64encode(pdf_bytes).decode("utf-8")
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=4096,
        messages=[{"role": "user", "content": [
            {"type": "document", "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": pdf_data,
            }},
            {"type": "text", "text": _PDF_EXTRACT_PROMPT},
        ]}],
    )
    return msg.content[0].text.strip()


class NotebookIn(BaseModel):
    name: str
    description: Optional[str] = None
    unit_id: Optional[int] = None

class NotebookSourceIn(BaseModel):
    task_id: Optional[str] = None
    filename: Optional[str] = None
    unit: Optional[str] = None
    title: Optional[str] = None

class SourceTopicsIn(BaseModel):
    topic_ids: list[int] = []


@router.get("/api/notebooks")
def list_notebooks(unit_id: Optional[int] = None):
    return db.get_notebooks(unit_id=unit_id)


@router.post("/api/notebooks", status_code=201)
def create_notebook(body: NotebookIn):
    rid = db.create_notebook(body.name, body.description, body.unit_id)
    return {"id": rid, "name": body.name, "description": body.description, "unit_id": body.unit_id}


@router.delete("/api/notebooks/sources/{source_id}", status_code=204)
def delete_notebook_source(source_id: int):
    db.delete_notebook_source(source_id)


@router.delete("/api/notebooks/{notebook_id}", status_code=204)
def delete_notebook(notebook_id: int):
    db.delete_notebook(notebook_id)


@router.get("/api/notebooks/{notebook_id}/sources")
def list_notebook_sources(notebook_id: int):
    return db.get_notebook_sources(notebook_id)


@router.get("/api/notebooks/{notebook_id}/topic-options")
def notebook_topic_options(notebook_id: int):
    """Topics in this notebook's unit — used to populate the per-PDF topic tag dropdown."""
    unit_id = db.get_notebook_unit_id(notebook_id)
    if not unit_id:
        return []
    return db.get_unit_topics(unit_id)


@router.put("/api/notebooks/sources/{source_id}/topics", status_code=204)
def set_notebook_source_topics(source_id: int, body: SourceTopicsIn):
    """Manually tag a PDF source with the topic(s) it covers (usually one)."""
    db.set_source_topics(source_id, body.topic_ids)


@router.post("/api/notebooks/{notebook_id}/sources", status_code=201)
def add_notebook_source(notebook_id: int, body: NotebookSourceIn):
    source_id = db.add_notebook_source(
        notebook_id, body.task_id, body.filename, body.unit, body.title
    )

    # Try to extract text from PDF if file exists on disk
    if body.filename and body.unit:
        unit_folders = _get_unit_folders()
        folder = unit_folders.get((body.unit or "").upper())
        if folder:
            pdf_path = folder / body.filename
            if pdf_path.exists():
                try:
                    extracted = _extract_pdf_text(pdf_path.read_bytes())
                    db.update_source_text(source_id, extracted)
                except Exception:
                    pass  # Best-effort; extraction failure is non-fatal

    return {"id": source_id}


@router.post("/api/notebooks/{notebook_id}/upload-source", status_code=201)
async def upload_notebook_source(
    notebook_id: int,
    file: UploadFile = File(...),
    title: str = Form(""),
):
    pdf_bytes = await file.read()
    filename = file.filename or "upload.pdf"
    source_title = title.strip() or filename
    source_id = db.add_notebook_source(notebook_id, None, filename, None, source_title)

    try:
        extracted = _extract_pdf_text(pdf_bytes)
        db.update_source_text(source_id, extracted)
    except Exception:
        pass

    return {"id": source_id}
