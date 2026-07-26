"""Planner units (lecture folders) and lecture groups management."""

import time
from datetime import date as dt_date
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from routers.planner.storage import (
    _load_groups,
    _load_units,
    _PLANNER_DIR,
    _save_groups,
    _save_units,
)

router = APIRouter()


class PlannerUnitIn(BaseModel):
    key:   str
    label: Optional[str] = None

class PlannerUnitPatchIn(BaseModel):
    label: str


@router.get("/api/planner/units")
def get_planner_units():
    return _load_units()


@router.post("/api/planner/units", status_code=201)
def create_planner_unit(body: PlannerUnitIn):
    units = _load_units()
    key = body.key.strip().upper()
    if any(u["key"] == key for u in units):
        raise HTTPException(status_code=409, detail="Unit already exists")
    folder_name = key
    new_unit = {"key": key, "label": body.label or key, "folder": folder_name}
    (_PLANNER_DIR / "lectures" / folder_name).mkdir(parents=True, exist_ok=True)
    units.append(new_unit)
    _save_units(units)
    return new_unit


@router.patch("/api/planner/units/{key}", status_code=204)
def update_planner_unit(key: str, body: PlannerUnitPatchIn):
    units = _load_units()
    for u in units:
        if u["key"] == key.upper():
            u["label"] = body.label
            _save_units(units)
            return
    raise HTTPException(status_code=404, detail="Unit not found")


@router.delete("/api/planner/units/{key}", status_code=204)
def delete_planner_unit(key: str):
    units = [u for u in _load_units() if u["key"] != key.upper()]
    _save_units(units)


class PlannerGroupIn(BaseModel):
    name: str
    lectureIds: List[str]
    estimatedDays: int
    startWhen: str = "tomorrow"
    unitKey: str = ""


class PlannerGroupPatchIn(BaseModel):
    name: Optional[str] = None
    lectureIds: Optional[List[str]] = None
    estimatedDays: Optional[int] = None

class GroupSequenceIn(BaseModel):
    sourceOrder: List[str]


@router.get("/api/planner/groups")
def get_planner_groups():
    return _load_groups()


@router.post("/api/planner/groups", status_code=201)
def create_planner_group(body: PlannerGroupIn):
    from datetime import timedelta
    groups = _load_groups()
    group_id = f"group-{int(time.time())}"
    today = dt_date.today()
    start_date = today.isoformat() if body.startWhen == "now" else (today + timedelta(days=1)).isoformat()
    groups.append({
        "id":            group_id,
        "name":          body.name,
        "lectureIds":    body.lectureIds,
        "sourceOrder":   list(body.lectureIds),
        "estimatedDays": body.estimatedDays,
        "createdDate":   today.isoformat(),
        "startDate":     start_date,
        "unitKey":       body.unitKey,
    })
    _save_groups(groups)
    return {"id": group_id}


@router.patch("/api/planner/groups/{group_id}", status_code=204)
def update_planner_group(group_id: str, body: PlannerGroupPatchIn):
    groups = _load_groups()
    for g in groups:
        if g["id"] == group_id:
            if body.name          is not None: g["name"]          = body.name
            if body.estimatedDays is not None: g["estimatedDays"] = body.estimatedDays
            if body.lectureIds    is not None:
                g["lectureIds"] = body.lectureIds
                # Preserve custom order; append any new IDs at the end
                existing_order = g.get("sourceOrder", [])
                new_set = set(body.lectureIds)
                g["sourceOrder"] = (
                    [lid for lid in existing_order if lid in new_set]
                    + [lid for lid in body.lectureIds if lid not in set(existing_order)]
                )
            _save_groups(groups)
            return
    raise HTTPException(status_code=404, detail="Group not found")


@router.delete("/api/planner/groups/{group_id}", status_code=204)
def delete_planner_group(group_id: str):
    groups = _load_groups()
    groups = [g for g in groups if g["id"] != group_id]
    _save_groups(groups)


@router.patch("/api/planner/groups/{group_id}/sequence", status_code=204)
def update_group_sequence(group_id: str, body: GroupSequenceIn):
    groups = _load_groups()
    for g in groups:
        if g["id"] == group_id:
            if set(body.sourceOrder) != set(g.get("lectureIds", [])):
                raise HTTPException(status_code=400, detail="sourceOrder must contain the same IDs as lectureIds")
            g["sourceOrder"] = body.sourceOrder
            _save_groups(groups)
            return
    raise HTTPException(status_code=404, detail="Group not found")
