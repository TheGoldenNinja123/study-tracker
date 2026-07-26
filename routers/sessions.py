"""Study session recording (with per-question results) and confidence ratings."""

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

import database as db

router = APIRouter()


class QuestionIn(BaseModel):
    text: str
    option_a: Optional[str] = None
    option_b: Optional[str] = None
    option_c: Optional[str] = None
    option_d: Optional[str] = None
    correct_answer: str
    user_answer: str
    bloom_level: str = "recall"
    outcome_id: Optional[int] = None
    minor_topic_id: Optional[int] = None

class SessionIn(BaseModel):
    name: str
    source_type: str
    subject_id: Optional[int] = None
    topic_id: Optional[int] = None
    questions: List[QuestionIn]

class RatingIn(BaseModel):
    outcome_id: int
    phase: str
    mechanism: int
    structure: int


# ── Sessions ───────────────────────────────────────────────────────────────────

@router.get("/api/sessions")
def get_sessions(unit_id: Optional[int] = None):
    return db.get_sessions(unit_id=unit_id)

@router.post("/api/sessions", status_code=201)
def create_session(body: SessionIn):
    session_id = db.create_session(body.name, body.source_type, body.subject_id, body.topic_id)
    for q in body.questions:
        db.create_question(
            session_id, q.text,
            q.option_a, q.option_b, q.option_c, q.option_d,
            q.correct_answer, q.user_answer, q.bloom_level, q.outcome_id,
            q.minor_topic_id,
        )
    return {"id": session_id}

@router.delete("/api/sessions/{session_id}", status_code=204)
def delete_session(session_id: int):
    db.delete_session(session_id)


# ── Confidence Ratings ──────────────────────────────────────────────────────────

@router.post("/api/ratings", status_code=204)
def save_ratings(body: List[RatingIn]):
    db.save_ratings([r.model_dump() for r in body])

@router.get("/api/ratings/outcomes")
def rating_outcomes():
    return db.get_outcomes_for_rating()

@router.get("/api/ratings/status")
def rating_status():
    return db.get_rating_status()
