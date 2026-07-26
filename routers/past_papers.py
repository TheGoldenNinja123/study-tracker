"""Past exam paper upload, listing, and deletion. Uploaded PDFs are parsed by
Claude into MCQ arrays used as style examples for quiz generation."""

import base64
import json
from typing import Optional

import anthropic
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

import database as db
from routers.quiz.shared import _parse_question_array

router = APIRouter()


@router.get("/api/past-papers")
def list_past_papers(unit_id: Optional[int] = None):
    return db.get_past_papers(unit_id=unit_id)


@router.post("/api/past-papers", status_code=201)
async def upload_past_paper(file: UploadFile = File(...), title: str = Form(""), unit_id: Optional[int] = Form(None)):
    pdf_bytes = await file.read()
    filename = file.filename or "past_paper.pdf"
    paper_title = title.strip() or filename

    extracted_questions = []
    extraction_error = None
    try:
        pdf_data = base64.standard_b64encode(pdf_bytes).decode("utf-8")
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model="claude-sonnet-4-5-20250929",
            max_tokens=16000,
            messages=[{"role": "user", "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_data}},
                {"type": "text", "text": (
                    "Extract ALL multiple choice questions from this past exam paper — do not skip any. "
                    "For each question return: the question stem, options A-D, and the correct answer letter. "
                    "If the answer key is not visible in the PDF, make your best inferred answer based on chemistry/biology knowledge. "
                    "For questions that reference diagrams/structures/graphs not reproducible as plain text, "
                    "include the question with a textual placeholder like '[see structure of compound X]' rather than skipping. "
                    "Return ONLY a JSON array of objects with keys: text, option_a, option_b, option_c, option_d, correct_answer. "
                    "Do NOT wrap in markdown code fences. Return ONLY the JSON array, no other text."
                )},
            ]}],
        )
        raw = msg.content[0].text.strip()
        extracted_questions, parse_err = _parse_question_array(raw)
        if parse_err and not extracted_questions:
            extraction_error = parse_err
    except anthropic.RateLimitError as e:
        extraction_error = (
            "Rate limit exceeded — this PDF is large enough to exhaust the per-minute "
            "input token quota in a single call. Try again in ~60 seconds, or split "
            "the PDF into smaller sections before uploading."
        )
    except Exception as e:
        extraction_error = str(e)

    if extraction_error and not extracted_questions:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {extraction_error}")

    paper_id = db.add_past_paper(filename, paper_title, json.dumps(extracted_questions), unit_id=unit_id)
    return {"id": paper_id, "n_questions": len(extracted_questions)}


@router.delete("/api/past-papers/{paper_id}", status_code=204)
def delete_past_paper(paper_id: int):
    db.delete_past_paper(paper_id)
