"""
ruflo_routes.py
───────────────
FastAPI router for all Ruflo-powered endpoints.
Mount in app.py with:
    from ruflo_routes import router as ruflo_router
    app.include_router(ruflo_router, prefix="/api/ruflo")
"""

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
import ruflo_agents as agents
import ruflo_client as rc
import ruflo_workers as workers

router = APIRouter(tags=["Ruflo"])


# ── Status ────────────────────────────────────────────────────

@router.get("/status")
def ruflo_status():
    up = rc.is_ruflo_available()
    result = {"ruflo_available": up}
    if up:
        result["cost_summary"] = rc.cost_summary()
    return result


# ── Memory ────────────────────────────────────────────────────

class MemorySearchIn(BaseModel):
    query: str
    namespace: str = "study-planner"
    limit: int = 5


@router.post("/memory/search")
def memory_search(body: MemorySearchIn):
    _require_ruflo()
    return rc.memory_search(body.query, body.namespace, body.limit)


@router.get("/memory/struggles")
def get_struggles(unit_id: int, limit: int = 5):
    _require_ruflo()
    return rc.memory_search(
        f"struggle unit {unit_id}", namespace="study-patterns", limit=limit
    )


@router.get("/memory/gaps")
def get_gaps(unit_id: int, limit: int = 5):
    _require_ruflo()
    return rc.memory_search(
        f"gap unit {unit_id}", namespace="gap-alerts", limit=limit
    )


# ── RAG ───────────────────────────────────────────────────────

@router.post("/rag/retrieve")
def rag_retrieve(query: str, unit_id: int, limit: int = 4):
    _require_ruflo()
    return rc.rag_retrieve(query, unit_id=unit_id, limit=limit)


# ── Enhanced Focus ────────────────────────────────────────────

class EnhancedFocusIn(BaseModel):
    unit_id: int
    base_prompt: str
    weak_outcome_names: list[str]


@router.post("/focus/enhance")
def enhance_focus(body: EnhancedFocusIn):
    enhanced = agents.enhance_focus_prompt_with_rag(
        base_prompt=body.base_prompt,
        unit_id=body.unit_id,
        weak_outcome_names=body.weak_outcome_names,
    )
    return {"enhanced_prompt": enhanced, "ruflo_enhanced": rc.is_ruflo_available()}


# ── Session Analysis ──────────────────────────────────────────

class SessionAnalysisIn(BaseModel):
    session_id: int
    unit_id: int


@router.post("/session/analyse")
def analyse_session(body: SessionAnalysisIn):
    _require_ruflo()
    conn = db.get_conn()
    wrong = conn.execute("""
        SELECT q.*, mt.name as minor_topic_name, lo.name as outcome_name
        FROM questions q
        LEFT JOIN minor_topics mt ON mt.id = q.minor_topic_id
        LEFT JOIN learning_outcomes lo ON lo.id = q.outcome_id
        WHERE q.session_id = ? AND q.correct_answer != q.user_answer
    """, (body.session_id,)).fetchall()
    conn.close()
    return agents.analyse_and_store_session_patterns(
        body.session_id, body.unit_id, [dict(w) for w in wrong]
    )


# ── Workers ───────────────────────────────────────────────────

@router.post("/workers/run/gap-detector")
def trigger_gap_detector(unit_id: Optional[int] = None):
    return workers.run_gap_detector(unit_id)


@router.post("/workers/run/focus-prewarm")
def trigger_prewarm(unit_id: Optional[int] = None):
    return workers.run_focus_prewarmer(unit_id)


@router.get("/workers/budget")
def check_budget(limit: int = 500_000):
    return workers.run_token_budget_check(limit)


# ── Study Goal ────────────────────────────────────────────────

class StudyGoalIn(BaseModel):
    unit_id: int
    goal: str
    deadline_days: int = 7


@router.post("/goal/create")
def create_goal(body: StudyGoalIn):
    focus_data = db.get_focus_planner_data(body.unit_id)
    weak = [o for o in focus_data if o.get("priority") in ("critical", "quiz", "confidence")]
    return agents.create_study_plan(
        unit_id=body.unit_id,
        goal_description=body.goal,
        deadline_days=body.deadline_days,
        weak_outcomes=weak,
    )


# ── Costs ─────────────────────────────────────────────────────

@router.get("/costs")
def get_costs(workflow: Optional[str] = None):
    return rc.cost_summary(workflow)


# ── Helper ────────────────────────────────────────────────────

def _require_ruflo():
    if not rc.is_ruflo_available():
        raise HTTPException(
            status_code=503,
            detail="Ruflo not available. Run: npx ruflo daemon start --start-all",
        )