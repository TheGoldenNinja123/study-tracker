"""WAM calculator: units with credit points, assessments with weights/marks.
All math happens client-side; this is pure CRUD."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import database as db

router = APIRouter()


class WamUnitIn(BaseModel):
    name: str
    credit_points: float = Field(10, gt=0, le=100)

class WamUnitPatch(BaseModel):
    name: Optional[str] = None
    credit_points: Optional[float] = Field(None, gt=0, le=100)

class WamAssessmentIn(BaseModel):
    name: str
    weight: float = Field(..., gt=0, le=100)
    mark: Optional[float] = Field(None, ge=0, le=100)

class WamAssessmentPatch(BaseModel):
    name: Optional[str] = None
    weight: Optional[float] = Field(None, gt=0, le=100)
    mark: Optional[float] = Field(None, ge=0, le=100)
    clear_mark: bool = False   # explicit flag — mark=None alone means "no change"


@router.get("/api/wam/units")
def list_wam_units():
    return db.get_wam_units()


@router.post("/api/wam/units", status_code=201)
def create_wam_unit(body: WamUnitIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Unit name is required.")
    uid = db.create_wam_unit(name, body.credit_points)
    return {"id": uid}


@router.patch("/api/wam/units/{unit_id}", status_code=204)
def update_wam_unit(unit_id: int, body: WamUnitPatch):
    db.update_wam_unit(unit_id, name=body.name, credit_points=body.credit_points)


@router.delete("/api/wam/units/{unit_id}", status_code=204)
def delete_wam_unit(unit_id: int):
    db.delete_wam_unit(unit_id)


@router.post("/api/wam/units/{unit_id}/assessments", status_code=201)
def create_wam_assessment(unit_id: int, body: WamAssessmentIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Assessment name is required.")
    aid = db.create_wam_assessment(unit_id, name, body.weight, body.mark)
    return {"id": aid}


@router.patch("/api/wam/assessments/{assessment_id}", status_code=204)
def update_wam_assessment(assessment_id: int, body: WamAssessmentPatch):
    mark = None if body.clear_mark else ("__unset__" if body.mark is None else body.mark)
    db.update_wam_assessment(assessment_id, name=body.name, weight=body.weight, mark=mark)


@router.delete("/api/wam/assessments/{assessment_id}", status_code=204)
def delete_wam_assessment(assessment_id: int):
    db.delete_wam_assessment(assessment_id)
