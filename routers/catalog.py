"""Curriculum catalog CRUD: units, subjects, topics, and learning outcomes."""

import re

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db

router = APIRouter()


class UnitIn(BaseModel):
    name: str
    planner_key: Optional[str] = None
    exam_date: Optional[str] = None   # YYYY-MM-DD


def _clean_exam_date(exam_date):
    """Empty string → None; anything else must be YYYY-MM-DD."""
    if not exam_date:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", exam_date):
        raise HTTPException(status_code=400, detail="exam_date must be YYYY-MM-DD")
    return exam_date

class SubjectIn(BaseModel):
    name: str
    unit_id: Optional[int] = None

class TopicIn(BaseModel):
    name: str
    subject_id: int

class OutcomeIn(BaseModel):
    name: str
    topic_id: int
    bloom_level: str = "recall"


# ── Units ─────────────────────────────────────────────────────────────────────

@router.get("/api/units")
def list_units():
    return db.get_units()

@router.post("/api/units", status_code=201)
def create_unit(body: UnitIn):
    exam_date = _clean_exam_date(body.exam_date)
    uid = db.create_unit(body.name, body.planner_key, exam_date)
    return {"id": uid, "name": body.name, "planner_key": body.planner_key,
            "exam_date": exam_date}

@router.put("/api/units/{unit_id}")
def update_unit(unit_id: int, body: UnitIn):
    exam_date = _clean_exam_date(body.exam_date)
    db.update_unit(unit_id, body.name, body.planner_key, exam_date)
    # Pull already-scheduled reviews inside the new exam horizon so nothing is
    # scheduled past the halfway-to-exam cap.
    recompressed = db.recompress_unit_reviews(unit_id) if exam_date else 0
    return {"ok": True, "recompressed": recompressed}

@router.delete("/api/units/{unit_id}", status_code=204)
def delete_unit(unit_id: int):
    db.delete_unit(unit_id)


# ── Subjects ───────────────────────────────────────────────────────────────────

@router.get("/api/subjects")
def get_subjects(unit_id: Optional[int] = None):
    return db.get_subjects(unit_id=unit_id)

@router.post("/api/subjects", status_code=201)
def create_subject(body: SubjectIn):
    rid = db.create_subject(body.name, body.unit_id)
    return {"id": rid, "name": body.name}

@router.patch("/api/subjects/{subject_id}", status_code=204)
def update_subject(subject_id: int, body: SubjectIn):
    db.update_subject(subject_id, body.name)

@router.delete("/api/subjects/{subject_id}", status_code=204)
def delete_subject(subject_id: int):
    db.delete_subject(subject_id)


# ── Topics ─────────────────────────────────────────────────────────────────────

@router.get("/api/subjects/{subject_id}/topics")
def get_topics(subject_id: int):
    return db.get_topics(subject_id)

@router.post("/api/topics", status_code=201)
def create_topic(body: TopicIn):
    rid = db.create_topic(body.name, body.subject_id)
    return {"id": rid, "name": body.name, "subject_id": body.subject_id}

@router.patch("/api/topics/{topic_id}", status_code=204)
def update_topic(topic_id: int, body: TopicIn):
    db.update_topic(topic_id, body.name)

@router.delete("/api/topics/{topic_id}", status_code=204)
def delete_topic(topic_id: int):
    db.delete_topic(topic_id)


# ── Outcomes ───────────────────────────────────────────────────────────────────

@router.get("/api/outcomes")
def get_all_outcomes():
    return db.get_all_outcomes()

@router.get("/api/topics/{topic_id}/outcomes")
def get_outcomes(topic_id: int):
    return db.get_outcomes(topic_id)

@router.post("/api/outcomes", status_code=201)
def create_outcome(body: OutcomeIn):
    rid = db.create_outcome(body.name, body.topic_id, body.bloom_level)
    return {"id": rid, "name": body.name, "topic_id": body.topic_id, "bloom_level": body.bloom_level}

@router.patch("/api/outcomes/{outcome_id}", status_code=204)
def update_outcome(outcome_id: int, body: OutcomeIn):
    db.update_outcome(outcome_id, body.name)

@router.delete("/api/outcomes/{outcome_id}", status_code=204)
def delete_outcome(outcome_id: int):
    db.delete_outcome(outcome_id)
