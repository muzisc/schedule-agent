"""提醒与通知。

`POST /reminders/tick` 是演示用的手动触发：不用等到下一分钟，
点一下就能看到"到点提醒"发生。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import REMINDER_PENDING
from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.reminder import Reminder
from app.models.user import User
from app.services import reminder_service

router = APIRouter(tags=["提醒"])


@router.get("/reminders", summary="我的提醒")
def list_reminders(
    limit: int = 50,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Reminder)
        .where(Reminder.user_id == user.id)
        .order_by(Reminder.fire_at.desc())
        .limit(limit)
    ).all()
    return ok(
        [
            {
                "id": row.id,
                "title": row.title,
                "body": row.body,
                "fire_at": row.fire_at.isoformat(timespec="minutes"),
                "status": row.status,
                "sent_at": row.sent_at.isoformat(timespec="minutes") if row.sent_at else None,
            }
            for row in rows
        ]
    )


@router.get("/notifications", summary="已送达的通知（站内）")
def notifications(
    limit: int = 20,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = reminder_service.recent(db, user.id, limit=limit)
    return ok(
        [
            {
                "id": row.id,
                "title": row.title,
                "body": row.body,
                "sent_at": row.sent_at.isoformat(timespec="minutes") if row.sent_at else None,
            }
            for row in rows
        ]
    )


@router.post("/reminders/tick", summary="立即扫描并发送到点提醒（演示用）")
def tick(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stats = reminder_service.tick(db, user_id=user.id)
    pending = db.scalar(
        select(Reminder.id)
        .where(Reminder.user_id == user.id, Reminder.status == REMINDER_PENDING)
        .limit(1)
    )
    return ok({**stats, "has_pending": pending is not None})


@router.post("/reminders/demo-fire", summary="把最近一条提醒提前到此刻并发送（演示用）")
def demo_fire(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.scalars(
        select(Reminder)
        .where(Reminder.user_id == user.id, Reminder.status == REMINDER_PENDING)
        .order_by(Reminder.fire_at, Reminder.id)
        .limit(1)
    ).first()
    if row is None:
        raise AppError("还没有待发送的提醒，先采用一份计划", code=1411, http_status=404)

    stats = reminder_service.tick(db, user_id=user.id, reminder_id=row.id)
    if not stats["sent"]:
        raise AppError("这条提醒已处理，请刷新后重试", 1411, 409)
    return ok({"reminder": row.title, **stats}, message="已触发")
