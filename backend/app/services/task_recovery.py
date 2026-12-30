"""普通任务的进度、延期与定向重排。时段到期不会自动记为完成。"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.core.constants import (
    PLAN_ACTIVE,
    PLAN_ARCHIVED,
    REMINDER_CANCELLED,
    REMINDER_PENDING,
    TASK_CANCELLED,
    TASK_DONE,
    TASK_TODO,
)
from app.core.errors import AppError
from app.models.plan import Plan
from app.models.reminder import Reminder
from app.models.task import Task
from app.services import planning_service as plans
from app.services.planning_engine import PlanResult, TaskSpec, generate, metrics


def unfinished(db, user, now):
    """只提醒有往日未确认时段或已过截止日的普通任务。"""
    midnight = datetime.combine(now.date(), time.min)
    missed = defaultdict(int)
    for item in plans.previous_active_items(db, user):
        if item.task_id and item.end_at <= midnight:
            missed[item.task_id] += item.minutes
    rows = db.scalars(
        select(Task)
        .where(
            Task.user_id == user.id,
            Task.status.notin_([TASK_DONE, TASK_CANCELLED]),
            (Task.id.in_(missed)) | (Task.deadline <= midnight),
        )
        .order_by(Task.priority.desc(), Task.id.desc())
    )
    return [
        {
            "id": t.id,
            "title": t.title,
            "remaining_min": t.remaining_min,
            "missed_min": missed.get(t.id, 0),
            "deadline": t.deadline,
            "expired": bool(t.deadline and t.deadline <= now),
        }
        for t in rows
    ]


def stop_reminders(db, user, item_ids):
    if not item_ids:
        return
    for reminder in db.scalars(
        select(Reminder).where(
            Reminder.user_id == user.id,
            Reminder.status == REMINDER_PENDING,
            Reminder.plan_item_id.in_(item_ids),
        )
    ):
        reminder.status = REMINDER_CANCELLED


def release(db, user, task, *, completed_item=None):
    """保留历史版本，停止撤下时段的提醒。分段完成只撤下对应的一段。"""
    previous = plans.latest_plan(db, user, PLAN_ACTIVE)
    slots = [i for i in previous.items if i.task_id == task.id] if previous else []
    if completed_item is not None:
        slots = [i for i in slots if i.id == completed_item]
        if not slots or task.status in (TASK_DONE, TASK_CANCELLED):
            raise AppError("该时段已处理或已变化，请刷新待办", 1411, 409)
        minutes = slots[0].minutes
        if minutes >= task.remaining_min:
            task.mark_done()
            slots = [i for i in previous.items if i.task_id == task.id]
        else:
            task.ensure_progress().completed_min += minutes
            if not any(
                i.task_id == task.id and i.id != completed_item for i in previous.items
            ):
                task.status = TASK_TODO
    if task.status in (TASK_CANCELLED, TASK_DONE) and task.queued:
        task.progress.queued = False
    if not slots:
        return
    ids = {i.id for i in slots}
    stop_reminders(db, user, ids)
    previous.status = PLAN_ARCHIVED
    current = Plan(
        user_id=user.id,
        version=plans.next_version(db, user.id),
        parent_plan_id=previous.id,
        status=PLAN_ACTIVE,
        horizon_start=previous.horizon_start,
        horizon_end=previous.horizon_end,
        goal="更新任务进度",
        summary="",
        metrics=metrics(PlanResult()),
    )
    db.add(current)
    db.flush()
    plans._carry_active_items(db, current, previous, skip_items=ids)
    # 这里是完整的生效计划，规划页也应展示所有保留项。
    current.metrics = {
        k: v
        for k, v in current.metrics.items()
        if k not in ("retained_item_ids", "request_range")
    }
    current.summary = f"任务进度已更新，当前计划还有 {len(current.items)} 段安排。"


def context_for(db, user, ids, start, days, now):
    tasks = db.scalars(
        select(Task)
        .where(
            Task.user_id == user.id,
            Task.id.in_(ids),
        )
        .order_by(Task.id)
    ).all()
    if len(tasks) != len(ids):
        raise AppError("部分任务不存在或已删除，请刷新后重试", 1404, 404)
    ctx = plans.load_context(
        db, user, start, days, keep_active=True, released_task_ids=tuple(ids)
    )
    ctx.tasks = []
    ctx.now = now
    for task in tasks:
        if task.status in (TASK_CANCELLED, TASK_DONE) or not task.remaining_min:
            raise AppError(f"「{task.title}」已结束，请先恢复为待办", 1411, 409)
        earliest = max(
            now, datetime.combine(start, time.min), task.earliest_start or datetime.min
        )
        if (
            task.deadline
            and earliest + timedelta(minutes=task.remaining_min) > task.deadline
        ):
            raise AppError(
                f"「{task.title}」在原截止时间前无法完成，请先在待办中核对截止时间",
                1411,
                409,
            )
        ctx.tasks.append(
            TaskSpec(
                task.id,
                task.title,
                task.priority,
                task.remaining_min,
                task.deadline,
                task.earliest_start,
                task.campus,
                tuple(task.tags or ()),
                daily_limit_min=task.progress.daily_limit_min
                if task.progress
                else None,
            )
        )
    return ctx


def preview(db, user, ids, start: date | None, days: int):
    now = datetime.now()
    if start is not None and start < now.date():
        raise AppError("请选择今天或之后的日期", 1405, 422)
    start = start or now.date()
    if start > date.max - timedelta(days=days):
        raise AppError("日期超出可排范围", 1405, 422)
    previous = plans.latest_plan(db, user, PLAN_ACTIVE)
    ctx = context_for(db, user, ids, start, days, now)
    result = generate(ctx)
    plans.ensure_feasible(result.conflicts)
    totals = defaultdict(int)
    for item in result.items:
        totals[item.task_id] += item.minutes
    missing = [t.title for t in ctx.tasks if totals[t.id] != t.estimate_min]
    if missing or result.unplaced:
        names = "、".join(missing or [t.title for t in result.unplaced])
        raise AppError(
            f"「{names}」没有足够的可用时段，请扩大范围或减少所选任务。原计划未变。",
            1410,
            409,
        )
    goal = "重新安排未完成任务"
    plan = plans.save_plan(
        db,
        user,
        ctx,
        result,
        goal,
        plans.snapshot(db, user, ctx),
        parent_plan_id=previous.id if previous else None,
        keep_active=True,
    )
    plan.metrics = {**plan.metrics, "reschedule_ids": ids, "warnings": result.notes}
    plan.summary = f"重排 {len(ids)} 项任务的剩余 {result.total_minutes} 分钟，保留其他安排和原截止时间。"
    payload = plans.plan_payload(plan)
    payload["diff"] = plans.diff_with_parent(db, plan)
    db.commit()
    return payload
