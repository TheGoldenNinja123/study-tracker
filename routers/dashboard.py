"""Dashboard and performance read-only views: bloom breakdown, review queue,
outcome mapping, minor-topic progress, and weakest/untested topic rankings."""

from typing import Optional

from fastapi import APIRouter

import database as db
from routers.quiz.shared import (
    _focus_priority_rank,
    _MASTERY_MIN_QUESTIONS,
    _topic_tier,
)

router = APIRouter()


@router.get("/api/dashboard/bloom")
def bloom_breakdown(subject_id: Optional[int] = None, topic_id: Optional[int] = None, unit_id: Optional[int] = None):
    return db.get_bloom_breakdown(subject_id, topic_id, unit_id)

@router.get("/api/dashboard/due-for-review")
def due_for_review(unit_id: Optional[int] = None):
    return db.get_due_for_review(unit_id)

@router.get("/api/dashboard/outcome-mapping")
def outcome_mapping(subject_id: Optional[int] = None, topic_id: Optional[int] = None, unit_id: Optional[int] = None):
    return db.get_outcome_mapping(subject_id, topic_id, unit_id)

@router.get("/api/dashboard/minor-topics")
def minor_topic_progress(unit_id: Optional[int] = None):
    return db.get_minor_topic_progress(unit_id=unit_id)

@router.get("/api/dashboard/notebook-sessions")
def notebook_sessions(unit_id: Optional[int] = None):
    return db.get_notebook_quiz_sessions(unit_id=unit_id)

@router.get("/api/minor-topics/all")
def all_minor_topics(unit_id: Optional[int] = None):
    """All minor topics for the given unit (with quiz accuracy), used by the session focus picker."""
    return db.get_all_minor_topics(unit_id=unit_id)


def _filter_minor_topics(topics, subject_id, topic_id):
    """Narrow a minor-topic list to a chosen subject and/or topic (by id)."""
    if subject_id is not None:
        topics = [m for m in topics if m.get("subject_id") == subject_id]
    if topic_id is not None:
        topics = [m for m in topics if m.get("topic_id") == topic_id]
    return topics


@router.get("/api/performance/weakest-topics")
def weakest_topics(unit_id: Optional[int] = None,
                   subject_id: Optional[int] = None,
                   topic_id: Optional[int] = None,
                   priority_order: Optional[str] = None):
    """Your quizzed micro-topics RANKED by accuracy, weakest first. Shows every topic
    you've answered (so a topic doesn't vanish the moment it crosses 70%) — the
    genuinely weak (<70%) sort to the top. Narrowed to the chosen subject/topic when
    those filters are set.

    `priority_order` switches the tier ranking:
      - default (None) — Performance display: weak → building → strong → mastered.
      - "session-focus" — review/session-focus targeting, splitting weak by how
        well-tested it is: weak(<10 Q) → building → weak(>=10 Q) → strong → mastered."""
    topics = _filter_minor_topics(db.get_all_minor_topics(unit_id=unit_id),
                                  subject_id, topic_id)
    answered = [m for m in topics
                if (m.get("question_count") or 0) > 0 and m.get("accuracy") is not None]
    # Rank under the 10-question mastery rule. Default puts still-needs-work first
    # (weak by accuracy, then building by fewest questions), proven strong/mastered last.
    if priority_order == "session-focus":
        def _key(m):
            qc   = m.get("question_count") or 0
            tier = _topic_tier(qc, m.get("accuracy"))
            return (_focus_priority_rank(tier, qc, due=bool(m.get("due"))), m["accuracy"], qc)
    else:
        _order = {"weak": 0, "building": 1, "strong": 2, "mastered": 3}
        def _key(m):
            tier = _topic_tier(m.get("question_count") or 0, m.get("accuracy"))
            return (_order.get(tier, 9), m["accuracy"], m.get("question_count") or 0)
    ranked = sorted(answered, key=_key)
    return [
        {
            "id":             m["id"],
            "name":           m["name"],
            "subject_name":   m.get("subject_name"),
            "topic_name":     m.get("topic_name"),
            "bloom_level":    m.get("bloom_level"),
            "accuracy":       m["accuracy"],
            "question_count": m.get("question_count") or 0,
            "tier":           _topic_tier(m.get("question_count") or 0, m.get("accuracy")),
            "questions_to_master": max(0, _MASTERY_MIN_QUESTIONS - (m.get("question_count") or 0)),
            "no_content":     bool(m.get("no_content")),
            "due":            bool(m.get("due")),
            "next_due":       m.get("next_due"),
        }
        for m in ranked[:25]
    ]


@router.get("/api/performance/untested-topics")
def untested_topics(unit_id: Optional[int] = None,
                    subject_id: Optional[int] = None,
                    topic_id: Optional[int] = None):
    """Minor topics that have never been quizzed (zero questions answered).
    Narrowed to the chosen subject/topic when those filters are set."""
    topics = _filter_minor_topics(db.get_all_minor_topics(unit_id=unit_id),
                                  subject_id, topic_id)
    untested = [m for m in topics if not (m.get("question_count") or 0)]
    untested.sort(key=lambda m: (m.get("subject_name") or "",
                                 m.get("topic_name") or "",
                                 m.get("name") or ""))
    return [
        {
            "name":         m["name"],
            "subject_name": m.get("subject_name"),
            "topic_name":   m.get("topic_name"),
        }
        for m in untested
    ]


@router.get("/api/reviews/due")
def due_reviews(unit_id: Optional[int] = None):
    """Spaced-repetition reviews due today or overdue (most overdue first)."""
    items = db.get_due_reviews(unit_id)
    return {"count": len(items), "items": items}


@router.get("/api/reviews/schedule")
def review_schedule(unit_id: Optional[int] = None):
    """Review Queue card data: due-now list + per-day counts for the next 14 days."""
    return db.get_review_schedule(unit_id)


@router.get("/api/dashboard/brief")
def study_brief():
    return db.get_study_brief()

@router.get("/api/dashboard/today-brief")
def today_brief():
    return db.get_today_brief()
