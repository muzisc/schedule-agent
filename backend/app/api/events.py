"""固定日程：会议、考试、出行等一次性安排。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_owned
from app.core.db import get_db
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.course import CalendarEvent
from app.models.plan import Plan, PlanItem
from app.models.reminder import Reminder
from app.models.user import User
from app.schemas.course import EventIn, EventOut
from app.services import reminder_service

router = APIRouter(prefix="/events", tags=["日程"])


def _related_events(db: Session, user_id: int, rows: list[CalendarEvent]) -> dict[int, list[int]]:
    """只关联同一份已确认计划中仍存在、且属于本次查询的日程。"""
    if not any(row.type == "travel" for row in rows):
        return {}
    groups = {
        plan_id: metrics.get("_event_ids", [])
        for plan_id, metrics in db.execute(
            select(Plan.id, Plan.metrics).where(
                Plan.user_id == user_id, Plan.status == "confirmed"
            )
        )
    }
    # 早期计划未保存日程 ID。提醒的 event{id}: 前缀保留了原始关联，
    # 即使提醒已经发出也能回溯，不按日期、标题或校区猜测。
    legacy = [pid for pid, ids in groups.items() if not ids]
    if legacy:
        for pid, key in db.execute(
            select(PlanItem.plan_id, Reminder.dedupe_key)
            .join(Reminder, Reminder.plan_item_id == PlanItem.id)
            .where(PlanItem.plan_id.in_(legacy), Reminder.user_id == user_id)
        ):
            prefix = key.partition(":")[0]
            if prefix.startswith("event") and prefix[5:].isdigit():
                groups[pid].append(int(prefix[5:]))

    events = {row.id: row for row in rows}
    links = {}
    for ids in groups.values():
        present = [eid for eid in dict.fromkeys(ids) if eid in events]
        for eid in present:
            links[eid] = [
                other for other in present
                if (events[eid].type == "travel") != (events[other].type == "travel")
            ]
    return links


@router.get("", summary="日程列表，可按时间范围筛选")
def list_events(
    start: datetime | None = Query(default=None, description="起始时间（含）"),
    end: datetime | None = Query(default=None, description="结束时间（不含）"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(CalendarEvent).where(CalendarEvent.user_id == user.id)
    if start is not None:
        stmt = stmt.where(CalendarEvent.end_at > start)
    if end is not None:
        stmt = stmt.where(CalendarEvent.start_at < end)
    rows = db.scalars(stmt.order_by(CalendarEvent.start_at)).all()
    related = _related_events(db, user.id, rows)
    return ok([
        {**EventOut.model_validate(row).model_dump(), "related_event_ids": related.get(row.id, [])}
        for row in rows
    ])


@router.post("", summary="新增日程")
def create_event(
    body: EventIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = CalendarEvent(user_id=user.id, **body.model_dump())
    db.add(event)
    db.commit()
    db.refresh(event)
    return ok(EventOut.model_validate(event).model_dump(), message="已添加")


@router.put("/{event_id}", summary="修改日程")
def update_event(
    event_id: int,
    body: EventIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = get_owned(db, CalendarEvent, event_id, user.id, "日程")
    if (event.title, event.start_at, event.end_at, event.campus) != (body.title, body.start_at, body.end_at, body.campus):
        reminder_service.cancel_for_event(db, event)
    for field, value in body.model_dump().items():
        setattr(event, field, value)
    db.commit()
    db.refresh(event)
    return ok(EventOut.model_validate(event).model_dump(), message="已保存")


@router.delete("/{event_id}", summary="删除日程")
def delete_event(
    event_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = get_owned(db, CalendarEvent, event_id, user.id, "日程")
    reminder_service.cancel_for_event(db, event)
    db.delete(event)
    db.commit()
    return ok(None, message="已删除")
