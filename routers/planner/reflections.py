"""End-of-day planner reflections and per-day quiz accuracy lookup."""

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

import database as db

router = APIRouter()


class PlannerReflectionIn(BaseModel):
    date: str
    energy: Optional[int] = None
    confusion: Optional[str] = None
    incomplete: Optional[List[dict]] = []
    what_clicked: Optional[str] = None
    tomorrow_focus: Optional[str] = None


@router.get("/api/planner/reflection/{date}")
def get_planner_reflection(date: str):
    result = db.get_planner_reflection(date)
    if not result:
        return {}
    return result


@router.post("/api/planner/reflection", status_code=204)
def save_planner_reflection(body: PlannerReflectionIn):
    db.save_planner_reflection(
        body.date, body.energy, body.confusion, body.incomplete,
        body.what_clicked, body.tomorrow_focus,
    )


@router.get("/api/planner/quiz-accuracy/{date}")
def get_today_quiz_accuracy(date: str):
    return db.get_today_quiz_accuracy(date)
