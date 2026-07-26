"""Minor (micro) topic management: PDF heading extraction, AI auto-designation
to learning outcomes, question backfill tagging, dedup, and free micro-topics."""

import json
import re
from typing import List, Optional

import anthropic
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

import database as db
from routers.planner.storage import _filter_headings
from routers.quiz.shared import _file_content_block

router = APIRouter()


class MinorTopicsIn(BaseModel):
    outcome_id: int
    names: List[str]
    source_pdf: Optional[str] = None

class NoContentIn(BaseModel):
    no_content: bool

class DesignationIn(BaseModel):
    heading: str
    outcome_id: int
    source_pdf: Optional[str] = None

class SaveDesignationsIn(BaseModel):
    designations: List[DesignationIn]

class FreeMicroTopicIn(BaseModel):
    name: str
    unit_id: int


@router.post("/api/minor-topics/extract")
async def extract_minor_topics(
    file: UploadFile = File(...),
    outcome_id: int = Form(...),
):
    file_bytes = await file.read()
    client  = anthropic.Anthropic()
    message = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        messages=[{
            "role": "user",
            "content": [
                _file_content_block(file_bytes, file.filename or ""),
                {
                    "type": "text",
                    "text": (
                        "Extract all section headings and subheadings from this document. "
                        "These will be used as study sub-topics. "
                        "Exclude: the document title, course name, author names, and generic headings "
                        "such as 'Learning Outcome', 'Learning Objectives', 'Overview', 'Introduction', "
                        "'Summary', 'References', or 'Table of Contents'. "
                        "Return them as a plain JSON array of strings, one heading per element. "
                        "Include only the heading text — no page numbers, numbering prefixes, or punctuation. "
                        "Return ONLY the JSON array, nothing else."
                    ),
                },
            ],
        }],
    )

    raw = message.content[0].text.strip()
    try:
        headings = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            raise HTTPException(status_code=500, detail="Could not parse headings from PDF response.")
        headings = json.loads(m.group())

    if not isinstance(headings, list):
        raise HTTPException(status_code=500, detail="Unexpected response format from extraction.")

    headings = _filter_headings([h for h in headings if isinstance(h, str)])
    return {"headings": headings, "outcome_id": outcome_id}


@router.post("/api/minor-topics/backfill")
def backfill_minor_topics(unit_id: Optional[int] = None):
    questions = db.get_questions_for_backfill(unit_id=unit_id)
    if not questions:
        return {"tagged": 0, "skipped": 0, "message": "No untagged questions found."}

    client = anthropic.Anthropic()

    # Group by outcome_id to fetch minor topics once per outcome
    by_outcome: dict[int, list] = {}
    for q in questions:
        by_outcome.setdefault(q["outcome_id"], []).append(q)

    tagged = 0
    skipped = 0

    for outcome_id, qs in by_outcome.items():
        minor_topics = db.get_minor_topics(outcome_id)
        if not minor_topics:
            skipped += len(qs)
            continue

        topics_text = "\n".join(
            f"{i+1}. {mt['name']}" for i, mt in enumerate(minor_topics)
        )

        for q in qs:
            prompt = (
                f"Match this quiz question to the single most relevant minor topic.\n"
                f"Reply with just the number, nothing else.\n\n"
                f"Question: {q['text']}\n"
                f"Options: A) {q.get('option_a','')}  B) {q.get('option_b','')}  "
                f"C) {q.get('option_c','')}  D) {q.get('option_d','')}\n\n"
                f"Minor topics:\n{topics_text}\n\n"
                f"Reply with a single number only."
            )
            try:
                resp = client.messages.create(
                    model="claude-haiku-4-5-20251001",
                    max_tokens=8,
                    messages=[{"role": "user", "content": prompt}],
                )
                raw = resp.content[0].text.strip()
                m = re.search(r"\d+", raw)
                if m:
                    idx = int(m.group())
                    if 1 <= idx <= len(minor_topics):
                        db.set_question_minor_topic(q["id"], minor_topics[idx - 1]["id"])
                        tagged += 1
                        continue
            except Exception:
                pass
            skipped += 1

    return {
        "tagged": tagged,
        "skipped": skipped,
        "message": f"Tagged {tagged} question(s). {skipped} skipped (no minor topics or API error).",
    }


@router.post("/api/minor-topics", status_code=201)
def save_minor_topics(body: MinorTopicsIn):
    db.save_minor_topics(body.outcome_id, body.names, body.source_pdf)
    return {"saved": len(body.names)}


@router.get("/api/outcomes/{outcome_id}/minor-topics")
def get_minor_topics(outcome_id: int):
    return db.get_minor_topics(outcome_id)


@router.post("/api/minor-topics/dedup")
def dedup_minor_topics():
    deleted = db.dedup_minor_topics()
    return {"deleted": deleted}


@router.post("/api/minor-topics/{minor_topic_id}/no-content", status_code=200)
def set_no_content(minor_topic_id: int, body: NoContentIn):
    db.set_minor_topic_no_content(minor_topic_id, body.no_content)
    return {"ok": True}


@router.post("/api/minor-topics/save-designations", status_code=201)
def save_designations(body: SaveDesignationsIn):
    """Save a list of heading→outcome designations as minor topics."""
    saved = 0
    for d in body.designations:
        db.save_minor_topics(d.outcome_id, [d.heading], d.source_pdf)
        saved += 1
    return {"saved": saved}


@router.post("/api/minor-topics/auto-designate")
async def auto_designate_minor_topics(
    file: UploadFile = File(...),
    unit_id: int = Form(...),
):
    """Extract headings from a PDF or image, then use AI to match each to the best learning outcome for the unit."""
    file_bytes = await file.read()
    filename   = file.filename

    client = anthropic.Anthropic()

    # Step 1: Extract headings from the file
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        messages=[{"role": "user", "content": [
            _file_content_block(file_bytes, filename or ""),
            {"type": "text", "text": (
                "Extract all section headings and subheadings from this document. "
                "Exclude: the document title, course name, author names, and generic headings "
                "such as 'Learning Outcome', 'Learning Objectives', 'Overview', 'Introduction', "
                "'Summary', 'References', or 'Table of Contents'. "
                "Return them as a plain JSON array of strings in the order they appear. "
                "Include only the heading text — no page numbers, prefixes, or punctuation. "
                "Return ONLY the JSON array, nothing else."
            )},
        ]}],
    )
    raw = msg.content[0].text.strip()
    try:
        headings = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            raise HTTPException(status_code=500, detail="Could not parse headings from PDF.")
        headings = json.loads(m.group())

    if not isinstance(headings, list):
        raise HTTPException(status_code=500, detail="Unexpected response format.")

    headings = _filter_headings([h for h in headings if isinstance(h, str)])
    return _designate_headings(headings, unit_id, filename)


def _designate_headings(headings: list, unit_id: int, source_name: str):
    """Match extracted headings to the unit's learning outcomes (one Haiku call).
    Shared by the PDF route and the Obsidian-note route."""
    client = anthropic.Anthropic()
    if not headings:
        return {"headings": [], "designations": [], "all_outcomes": [], "source_pdf": source_name}

    # Step 2: Get all outcomes for this unit, deduplicated by (topic_id, name)
    # Each logical outcome has 3 bloom-level variants; we keep only one per name+topic.
    all_outcomes = db.get_all_outcomes()
    unit_subjects = db.get_subjects(unit_id=unit_id)
    unit_subject_ids = {s["id"] for s in unit_subjects}
    all_unit_outcomes = [o for o in all_outcomes if o["subject_id"] in unit_subject_ids]

    seen_keys: set = set()
    unit_outcomes: list = []
    for o in all_unit_outcomes:
        key = (o["topic_id"], o["name"])
        if key not in seen_keys:
            seen_keys.add(key)
            unit_outcomes.append(o)

    if not unit_outcomes:
        return {
            "headings": headings,
            "designations": [{"heading": h, "outcome_id": None, "outcome_name": None, "topic_name": None}
                             for h in headings],
            "all_outcomes": [],
            "source_pdf": source_name,
        }

    # Step 3: Single Claude call to match ALL headings to outcomes
    outcomes_text = "\n".join(
        f"{i+1}. [{o['topic_name']}] {o['name']}" for i, o in enumerate(unit_outcomes)
    )
    headings_text = "\n".join(f"{i+1}. {h}" for i, h in enumerate(headings))

    prompt = (
        "Match each slide heading to the best-fitting learning outcome. "
        "Return a JSON array of integers — one per heading, in the same order — "
        "where each integer is the outcome number (1-based), or 0 if no outcome fits.\n\n"
        f"Learning outcomes:\n{outcomes_text}\n\n"
        f"Headings:\n{headings_text}\n\n"
        "Return ONLY a JSON array of integers. Example: [3, 1, 0, 2]"
    )

    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        raw_match = resp.content[0].text.strip()
        try:
            matches = json.loads(raw_match)
        except json.JSONDecodeError:
            m2 = re.search(r"\[.*?\]", raw_match, re.DOTALL)
            matches = json.loads(m2.group()) if m2 else [0] * len(headings)
        if not isinstance(matches, list):
            matches = [0] * len(headings)
    except Exception:
        matches = [0] * len(headings)

    designations = []
    for i, heading in enumerate(headings):
        idx = matches[i] if i < len(matches) else 0
        if isinstance(idx, int) and 1 <= idx <= len(unit_outcomes):
            o = unit_outcomes[idx - 1]
            designations.append({
                "heading":      heading,
                "outcome_id":   o["id"],
                "outcome_name": o["name"],
                "topic_name":   o["topic_name"],
            })
        else:
            designations.append({
                "heading":      heading,
                "outcome_id":   None,
                "outcome_name": None,
                "topic_name":   None,
            })

    return {
        "headings":     headings,
        "designations": designations,
        "all_outcomes": [{"id": o["id"], "name": o["name"], "topic_name": o["topic_name"]}
                         for o in unit_outcomes],
        "source_pdf":   source_name,
    }


@router.post("/api/learning-outcomes/extract-from-pdf")
async def extract_outcomes_from_pdf(
    file: UploadFile = File(...),
    topic_id: int = Form(...),
):
    """Extract learning outcome bullet points from a PDF or image using Claude."""
    file_bytes = await file.read()

    client  = anthropic.Anthropic()
    message = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        messages=[{
            "role": "user",
            "content": [
                _file_content_block(file_bytes, file.filename or ""),
                {
                    "type": "text",
                    "text": (
                        "Extract all learning outcomes or learning objectives from this document. "
                        "These are typically listed as bullet points or numbered items describing "
                        "what students should know or be able to do. "
                        "Return them as a plain JSON array of strings, one per outcome, "
                        "preserving the full wording of each. "
                        "Return ONLY the JSON array, nothing else."
                    ),
                },
            ],
        }],
    )

    raw = message.content[0].text.strip()
    try:
        outcomes = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            raise HTTPException(status_code=500, detail="Could not parse outcomes from file response.")
        outcomes = json.loads(m.group())

    if not isinstance(outcomes, list):
        raise HTTPException(status_code=500, detail="Unexpected response format from extraction.")

    outcomes = [o.strip() for o in outcomes if isinstance(o, str) and o.strip()]
    return {"outcomes": outcomes, "topic_id": topic_id}


@router.delete("/api/minor-topics/{minor_topic_id}", status_code=204)
def delete_minor_topic(minor_topic_id: int):
    db.delete_minor_topic(minor_topic_id)


# ── Free Micro-Topics ────────────────────────────────────────────────────────

@router.get("/api/free-micro-topics")
def list_free_micro_topics(unit_id: int):
    return db.get_free_minor_topics(unit_id)

@router.post("/api/free-micro-topics", status_code=201)
def create_free_micro_topic(body: FreeMicroTopicIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required.")
    outcome_id = db.get_or_create_free_outcome(body.unit_id)
    db.save_minor_topics(outcome_id, [name], source_pdf=None)
    return {"ok": True}
