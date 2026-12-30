"""周视图数据：把课程、日程、当前计划一次查出来。

前端周视图只调这一个接口，避免三个接口各失败一次。
"""

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import PLAN_ACTIVE
from app.core.db import get_db
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.course import CalendarEvent, Course
from app.models.user import User, UserPreference
from app.services import planning_service
from app.services.weeks import active_in_range, parse_weeks, teaching_week

router = APIRouter(prefix="/schedule", tags=["周视图"])


@router.get("/week", summary="一周的课程 / 日程 / 计划")
def week(
    start: date = Query(description="这周周一，例如 2026-11-02"),
    days: int = Query(default=7, ge=1, le=14),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    start_dt = datetime.combine(start, time.min)
    end_dt = start_dt + timedelta(days=days)
    week_days = [start + timedelta(days=offset) for offset in range(days)]

    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    semester_start = pref.semester_start if pref is not None else None

    courses = [
        {
            "id": row.id,
            "name": row.name,
            "weekday": row.weekday,
            "start_time": row.start_time.strftime("%H:%M"),
            "end_time": row.end_time.strftime("%H:%M"),
            "location": row.location,
            "campus": row.campus,
            "weeks": row.weeks,
            "color": row.color,
        }
        for row in db.scalars(
            select(Course).where(Course.user_id == user.id).order_by(Course.start_time)
        ).all()
        if active_in_range(parse_weeks(row.weeks), semester_start, week_days, row.weekday)
    ]

    if semester_start is None:
        week_info = None
    else:
        numbers = [teaching_week(semester_start, day) for day in week_days]
        week_info = {"start": min(numbers), "end": max(numbers)}

    events = [
        {
            "id": row.id,
            "title": row.title,
            "start": row.start_at.isoformat(timespec="minutes"),
            "end": row.end_at.isoformat(timespec="minutes"),
            "campus": row.campus,
            "type": row.type,
            "location": row.location,
            "reason": row.note,
        }
        for row in db.scalars(
            select(CalendarEvent)
            .where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.end_at > start_dt,
                CalendarEvent.start_at < end_dt,
            )
            .order_by(CalendarEvent.start_at)
        ).all()
    ]

    plan = planning_service.latest_plan(db, user, PLAN_ACTIVE)
    plan_items = planning_service.week_items(db, user, start_dt, end_dt)

    return ok(
        {
            "start": start.isoformat(),
            "days": days,
            "courses": courses,
            "events": events,
            "plan_items": plan_items,
            "teaching_week": week_info,
            "semester_start": semester_start.isoformat() if semester_start else None,
            "plan": None
            if plan is None
            else {
                "id": plan.id,
                "version": plan.version,
                "summary": plan.summary,
                "horizon_start": plan.horizon_start.isoformat(),
                "horizon_end": plan.horizon_end.isoformat(),
            },
        }
    )
