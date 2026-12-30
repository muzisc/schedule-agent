"""站内提醒服务。

创建时用 dedupe_key 去重。扫描时筛选待发送的到期记录，
更新前再次核对状态，避免并发扫描重复计数或覆盖已取消的提醒。

后台定时扫描可能产生延迟。手动扫描只处理当前用户的提醒，
演示触发可将当前用户指定的一条待发提醒提前送达。
"""

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import REMINDER_CANCELLED, REMINDER_PENDING, REMINDER_SENT
from app.models.plan import Plan
from app.models.reminder import Reminder
from app.models.user import User


def build_dedupe_key(plan_id: int, item_id: int, fire_at: datetime) -> str:
    return f"plan{plan_id}:item{item_id}:{fire_at:%Y%m%d%H%M}"


def create_for_plan(db: Session, user: User, plan: Plan, event_ids=None) -> int:
    """给计划里的每一条安排建提醒。已经存在的（同 key）跳过。"""
    now = datetime.now()
    before = timedelta(minutes=settings.remind_before_min)
    created = 0

    # 一次把这版计划已有的提醒 key 查出来，避免每条安排再查一次库（N+1）
    item_ids = [item.id for item in plan.items]
    existing_keys = (
        set(
            db.scalars(
                select(Reminder.dedupe_key).where(Reminder.plan_item_id.in_(item_ids))
            ).all()
        )
        if item_ids
        else set()
    )

    for item in plan.items:
        fire_at = item.start_at - before
        if fire_at <= now:
            # 已经过点的安排不补发；但如果还没结束（马上要做），就立刻提醒
            if item.end_at <= now:
                continue
            fire_at = now + timedelta(seconds=5)

        key = build_dedupe_key(plan.id, item.id, fire_at)
        if event_ids:
            key = f"event{event_ids[item.id]}:{key}"
        if key in existing_keys:
            continue
        existing_keys.add(key)

        db.add(
            Reminder(
                user_id=user.id,
                plan_item_id=item.id,
                fire_at=fire_at,
                status=REMINDER_PENDING,
                title=f"还有 {settings.remind_before_min} 分钟：{item.title}",
                body=f"{item.start_at:%H:%M}-{item.end_at:%H:%M} 在{item.campus or '常在校区'}",
                dedupe_key=key,
            )
        )
        created += 1
    return created


def cancel_for_event(db, event):
    for row in db.scalars(select(Reminder).where(
        Reminder.user_id == event.user_id, Reminder.status == REMINDER_PENDING,
        Reminder.dedupe_key.startswith(f"event{event.id}:"),
    )):
        row.status = REMINDER_CANCELLED


def tick(
    db: Session, limit: int = 50, *, user_id: int | None = None, reminder_id: int | None = None
) -> dict:
    """后台全局扫描，手动扫描限定本人，演示只提前发送本人指定的一条。"""
    now = datetime.now()
    conditions = [Reminder.status == REMINDER_PENDING]
    values = {"status": REMINDER_SENT, "sent_at": now}
    if user_id is not None:
        conditions.append(Reminder.user_id == user_id)
    if reminder_id is None:
        conditions.append(Reminder.fire_at <= now)
    else:
        if user_id is None:
            raise ValueError("演示触发必须指定用户")
        conditions.append(Reminder.id == reminder_id)
        values["fire_at"] = now

    due = db.scalars(
        select(Reminder.id)
        .where(*conditions)
        .order_by(Reminder.fire_at, Reminder.id)
        .limit(limit)
    ).all()
    sent = 0
    if due:
        # 写入时再次判断状态，避免并发扫描重复计数或覆盖已取消的提醒。
        sent = db.execute(
            update(Reminder).where(Reminder.id.in_(due), *conditions).values(**values)
        ).rowcount
    db.commit()
    return {"due": len(due), "sent": sent}


def recent(db: Session, user_id: int, limit: int = 20) -> list[Reminder]:
    return list(
        db.scalars(
            select(Reminder)
            .where(Reminder.user_id == user_id, Reminder.status == REMINDER_SENT)
            .order_by(Reminder.sent_at.desc())
            .limit(limit)
        ).all()
    )
