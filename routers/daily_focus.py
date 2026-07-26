"""Daily focus checklist (per-unit micro-topic targets for the day) and study
activity tracking (time pings + calendar heatmap)."""

from datetime import date as dt_date
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
from routers.planner.storage import _record_review_done

router = APIRouter()


class DailyFocusSetIn(BaseModel):
    unit_id:          int
    minor_topic_ids:  List[int]
    force:            bool = False   # if True, replace even if already set today

class DailyFocusCheckIn(BaseModel):
    unit_id:          int
    minor_topic_id:   int
    checked:          bool

class DailyFocusBulkCheckIn(BaseModel):
    unit_id:          int
    minor_topic_ids:  List[int]

class ActivityPingIn(BaseModel):
    seconds: int


@router.get("/api/daily-focus")
def get_daily_focus_ep(unit_id: Optional[int] = None):
    from datetime import date
    return db.get_daily_focus(date.today().isoformat(), unit_id=unit_id)

@router.get("/api/daily-focus/has")
def has_daily_focus_ep(unit_id: int):
    from datetime import date
    return {"has_focus": db.has_daily_focus(date.today().isoformat(), unit_id)}

@router.post("/api/daily-focus/set", status_code=200)
def set_daily_focus_ep(body: DailyFocusSetIn):
    from datetime import date
    today = date.today().isoformat()
    if not body.force and db.has_daily_focus(today, body.unit_id):
        return {"saved": False, "reason": "already_set"}
    db.set_daily_focus(today, body.unit_id, body.minor_topic_ids)
    return {"saved": True}

@router.post("/api/daily-focus/check", status_code=204)
def check_daily_focus_ep(body: DailyFocusCheckIn):
    from datetime import date
    db.check_daily_focus(date.today().isoformat(), body.unit_id, body.minor_topic_id, body.checked)
    if body.checked:
        _record_review_done(body.minor_topic_id)

@router.post("/api/daily-focus/check-bulk", status_code=204)
def check_daily_focus_bulk_ep(body: DailyFocusBulkCheckIn):
    from datetime import date
    today = date.today().isoformat()
    for tid in body.minor_topic_ids:
        db.check_daily_focus(today, body.unit_id, tid, True)
        _record_review_done(tid)


@router.post("/api/activity/ping", status_code=204)
def activity_ping_ep(body: ActivityPingIn):
    # Clamp to a sane per-ping range so a stale tab or bad payload can't skew totals.
    secs = max(0, min(int(body.seconds), 1800))
    db.record_activity(secs)

@router.get("/api/activity/calendar")
def activity_calendar_ep(month: str):
    # month = "YYYY-MM" — returns that month's per-day data plus all-time summary.
    import calendar as _cal
    try:
        year, mon = int(month[:4]), int(month[5:7])
        start = dt_date(year, mon, 1)
    except (ValueError, IndexError):
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")
    end = dt_date(year, mon, _cal.monthrange(year, mon)[1])
    return {
        "month":   month,
        "days":    db.get_activity_calendar(start.isoformat(), end.isoformat()),
        "summary": db.get_activity_summary(),
    }
