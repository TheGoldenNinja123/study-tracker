"""Mistakes review: list outstanding wrong questions, re-serve them as a quiz,
and record re-attempts so corrected questions drop out of the mistakes pile."""

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

import database as db
from routers.quiz.shared import QuizAnswerIn

router = APIRouter()


class MistakesQuizIn(BaseModel):
    unit_id:    Optional[int] = None
    subject_id: Optional[int] = None
    topic_id:   Optional[int] = None
    n:          int = 20

class MistakesSubmitIn(BaseModel):
    session_name: str
    questions_with_answers: List[QuizAnswerIn]
    unit_id: Optional[int] = None


@router.get("/api/mistakes")
def list_mistakes(unit_id: Optional[int] = None,
                  subject_id: Optional[int] = None,
                  topic_id: Optional[int] = None):
    """Overview of the student's outstanding mistakes — total plus a breakdown by
    subject → topic — so the Mistakes page can show where to focus. Under the
    double-pass rule the response also counts corrected mistakes: `confirm` =
    gap elapsed, quizzable now; `waiting` = still sitting out the gap."""
    all_qs = db.get_wrong_questions(unit_id=unit_id, subject_id=subject_id,
                                    topic_id=topic_id, only_unresolved=True,
                                    include_waiting=True)
    qs = [q for q in all_qs if q["status"] != "waiting"]
    n_waiting = len(all_qs) - len(qs)
    n_confirm = sum(1 for q in qs if q["status"] == "confirm")
    by_subject: dict = {}
    for q in qs:
        sid = q["subject_id"]
        s = by_subject.setdefault(sid, {
            "subject_id": sid, "subject_name": q["subject_name"],
            "count": 0, "_topics": {},
        })
        s["count"] += 1
        tid = q["topic_id"]
        tp = s["_topics"].setdefault(tid, {
            "topic_id": tid, "topic_name": q["topic_name"], "count": 0,
        })
        tp["count"] += 1
    subjects_out = []
    for s in by_subject.values():
        topics = sorted(s.pop("_topics").values(), key=lambda t: -t["count"])
        s["topics"] = topics
        subjects_out.append(s)
    subjects_out.sort(key=lambda s: -s["count"])
    return {"total": len(qs), "confirm": n_confirm, "waiting": n_waiting,
            "by_subject": subjects_out}


@router.post("/api/mistakes/quiz")
def build_mistakes_quiz(body: MistakesQuizIn):
    """Return up to `n` of the student's actual wrong questions (the stored MCQs,
    most-missed first) as a quiz payload to re-test exactly what they got wrong."""
    qs = db.get_wrong_questions(unit_id=body.unit_id, subject_id=body.subject_id,
                                topic_id=body.topic_id, only_unresolved=True)
    import random
    n = max(1, min(body.n, 50))
    selected = qs[:n]
    random.shuffle(selected)  # don't always present in the same order
    return {"questions": selected, "available": len(qs)}


@router.post("/api/mistakes/submit")
def submit_mistakes_quiz(body: MistakesSubmitIn):
    """Persist a mistakes-review attempt. Saved as source_type='mistakes' and
    linked by minor_topic_id so correct re-answers update topic accuracy and the
    question drops out of the outstanding-mistakes pile."""
    session_id = db.create_session(body.session_name, "mistakes", None, None)
    correct = 0
    for q in body.questions_with_answers:
        db.create_question(
            session_id,
            q.text, q.option_a, q.option_b, q.option_c, q.option_d,
            q.correct_answer, q.user_answer,
            q.bloom_level, None, q.minor_topic_id,
        )
        if q.user_answer == q.correct_answer:
            correct += 1

    # Spaced repetition: grade due reviews / schedule newly graduated topics.
    try:
        db.schedule_after_session(session_id)
    except Exception as exc:
        print(f"[spaced-rep] scheduling failed for session {session_id}: {exc}")

    return {"session_id": session_id, "correct": correct,
            "total": len(body.questions_with_answers)}
