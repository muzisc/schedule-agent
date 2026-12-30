"""数据库 ↔ 排程引擎的适配层。

引擎只认 dataclass；这一层负责把课表、日程、校车、任务、偏好查出来喂给它，
再把排出来的结果存成 `plans` / `plan_items`。

这样做的好处：引擎可以脱离数据库测试（tests/test_planning_engine.py），
而这一层的测试只关心"查得对不对、存得对不对"。
"""

import json
import re
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from hashlib import sha256

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.constants import (
    CAMPUS_INNOVATION,
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
    CAMPUS_TIANMUHU,
    HOME_CAMPUS,
    NAMED_CAMPUSES,
    PLAN_ACTIVE,
    PLAN_ARCHIVED,
    PLAN_DRAFT,
    REMINDER_CANCELLED,
    REMINDER_PENDING,
    TASK_CANCELLED,
    TASK_PLANNED,
    TASK_TODO,
)
from app.core.errors import AppError
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.plan import Plan, PlanItem
from app.models.reminder import Reminder
from app.models.task import Task
from app.models.user import User, UserPreference
from app.services import reminder_service
from app.services.planning_engine import (
    BusLeg,
    CourseSpec,
    EngineContext,
    EventSpec,
    PlannedItem,
    PlanResult,
    Preferences,
    TaskSpec,
)
from app.services.planning_engine import diff as engine_diff
from app.services.planning_engine import metrics as engine_metrics
from app.services.planning_engine.engine import prepare
from app.services.planning_engine.repair import validation_busy
from app.services.planning_engine.validate import HARD_KINDS, validate
from app.services.weeks import parse_weeks

CAMPUS_ALIASES = {
    "将军路": CAMPUS_JIANGJUNLU,
    "明故宫": CAMPUS_MINGGUGONG,
    "天目湖": CAMPUS_TIANMUHU,
    "创新港": CAMPUS_INNOVATION,
}
_ORIGIN_RE = re.compile(r"(?:从|由|我在)\s*(将军路|明故宫|天目湖|创新港)(?:校区)?")


def parse_origin(goal: str) -> str | None:
    """从"从将军路出发去天目湖"里取出出发校区；没写就返回 None。"""
    match = _ORIGIN_RE.search(goal or "")
    if not match:
        return None
    return CAMPUS_ALIASES.get(match.group(1))


def infer_home_campus(db: Session, user: User) -> str:
    """按课表推断用户常在校区。

    课表是用户真实的活动地点：如果所有课都在天目湖，
    就不能把"去天目湖"当成从将军路出发的跨校区任务。
    没有课表时退回默认校区。
    """
    rows = db.execute(
        select(Course.campus, func.count(Course.id))
        .where(Course.user_id == user.id, Course.campus.in_(NAMED_CAMPUSES))
        .group_by(Course.campus)
    ).all()
    if rows:
        return max(rows, key=lambda row: row[1])[0]
    return HOME_CAMPUS


def load_preferences(db: Session, user: User) -> Preferences:
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    home_campus = infer_home_campus(db, user)
    if pref is None:
        return Preferences(home_campus=home_campus)
    return Preferences(
        wake=pref.wake_time,
        sleep=pref.sleep_time,
        focus_block_min=pref.focus_block_min,
        buffer_min=pref.buffer_min,
        daily_limit_min=pref.daily_limit_min,
        avoid_weekend=pref.avoid_weekend,
        home_campus=home_campus,
        semester_start=pref.semester_start,
        avoid_noon=pref.avoid_noon,
    )


def load_context(
    db: Session,
    user: User,
    horizon_start: date,
    horizon_days: int,
    extra_tasks: list[TaskSpec] | None = None,
    origin_campus: str | None = None,
    keep_active: bool = False,
    released_task_ids: tuple[int, ...] = (),
    released_event_id: int | None = None,
) -> EngineContext:
    """把用户在规划窗口内的所有约束和待办装进引擎。

    origin_campus 是用户在句子里明确说的出发校区（"从将军路出发"）；
    没说就用课表推断出的常在校区。
    """
    window_start = datetime.combine(horizon_start, time.min)
    window_end = datetime.combine(horizon_start + timedelta(days=horizon_days), time.min)

    courses = [
        CourseSpec(
            weekday=row.weekday,
            start=row.start_time,
            end=row.end_time,
            title=row.name,
            campus=row.campus,
            weeks=parse_weeks(row.weeks),
        )
        for row in db.scalars(select(Course).where(Course.user_id == user.id)).all()
    ]

    events = [
        EventSpec(
            title=row.title,
            start=row.start_at,
            end=row.end_at,
            campus=row.campus,
            is_travel=row.type == "travel",
        )
        for row in db.scalars(
            select(CalendarEvent)
            .where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.end_at > window_start,
                CalendarEvent.start_at < window_end,
            )
            .order_by(CalendarEvent.start_at)
        ).all()
        if row.id != released_event_id
    ]

    buses = [
        BusLeg(
            from_campus=row.from_campus,
            to_campus=row.to_campus,
            depart=row.depart_at,
            arrive=row.arrive_at,
            weekday_mask=row.weekday_mask,
            route=row.route,
        )
        for row in db.scalars(select(BusSchedule)).all()
    ]

    tasks = [
        TaskSpec(
            id=row.id,
            title=row.title,
            priority=row.priority,
            estimate_min=row.remaining_min,
            daily_limit_min=row.progress.daily_limit_min if row.progress else None,
            deadline=row.deadline,
            earliest_start=row.earliest_start,
            campus=row.campus,
            tags=tuple(row.tags or ()),
        )
        for row in db.scalars(
            select(Task)
            .where(
                Task.user_id == user.id,
                # planned 也要参与：用户对已采用的计划不满意时，要能整体重排
                Task.status.in_([TASK_TODO, TASK_PLANNED]),
                # 已逾期的任务不参与排程：先让用户处理或改截止时间
                or_(Task.deadline.is_(None), Task.deadline >= datetime.now()),
            )
            .order_by(Task.deadline.is_(None), Task.deadline)
        ).all()
    ]

    now = datetime.now()
    extra = [
        task
        for task in (extra_tasks or [])
        if task.deadline is None or task.deadline >= now
    ]

    prefs = load_preferences(db, user)
    if origin_campus:
        prefs = replace(prefs, home_campus=origin_campus)

    if keep_active:
        extra = [
            replace(task, requested_day=horizon_start)
            if task.earliest_start and task.earliest_start.date() == horizon_start
            else task for task in extra
        ]
        active_items = previous_active_items(db, user)
        reserved_ids = {item.task_id for item in active_items}
        tasks = [
            task for task in tasks if task.id not in reserved_ids
            and (task.deadline is None or task.deadline > window_start)
            and (task.earliest_start is None or task.earliest_start < window_end)
        ]
        usage = {}
        padding = timedelta(minutes=prefs.buffer_min)
        for item in active_items:
            if item.task_id in released_task_ids:
                continue
            if item.end_at <= window_start or item.start_at >= window_end:
                continue
            events.append(EventSpec(
                item.title, item.start_at - padding, item.end_at + padding, item.campus
            ))
            day = item.start_at.date().isoformat()
            usage[day] = usage.get(day, 0) + item.minutes
        prefs = replace(prefs, reserved_minutes=tuple(sorted(usage.items())))

    return EngineContext(
        horizon_start=horizon_start,
        horizon_days=horizon_days,
        prefs=prefs,
        courses=courses,
        events=events,
        buses=buses,
        tasks=tasks + extra,
    )


def overdue_task_count(db: Session, user: User) -> int:
    """统计已逾期、但还没完成/取消的任务，用于计划提醒。"""
    now = datetime.now()
    rows = db.scalars(
        select(Task.id).where(
            Task.user_id == user.id,
            Task.status.in_([TASK_TODO, TASK_PLANNED]),
            Task.deadline.is_not(None),
            Task.deadline < now,
        )
    ).all()
    return len(rows)


def snapshot(db: Session, user: User, context: EngineContext) -> str:
    """记录排程时的持久化输入，排除本轮临时任务和一次性偏好修改。"""
    active = latest_plan(db, user, PLAN_ACTIVE)
    prefs = asdict(context.prefs)
    prefs.pop("work_limit_min", None)  # 用户本轮输入，保存到 _overrides 供采用时复验
    if not prefs["reserved_minutes"]:
        prefs.pop("reserved_minutes")  # 无预留工时时兼容不含此字段的快照
    inputs = [active.id if active else None, prefs]
    for rows in (context.courses, context.events, context.buses,
                 [task for task in context.tasks if task.id is not None]):
        records = []
        for row in rows:
            values = asdict(row)
            values.pop("requested_day", None)  # 仅临时排程使用，保持已有快照兼容
            if values.get("daily_limit_min") is None:
                values.pop("daily_limit_min", None)
            records.append(json.dumps(values, sort_keys=True, default=str))
        inputs.append(sorted(records))
    return sha256(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest()


def ensure_feasible(conflicts):
    # 未排入的任务不会写入日历，允许用户接受部分解。
    for conflict in conflicts:
        if conflict.kind in HARD_KINDS and conflict.kind != "unplaced":
            raise AppError(f"{conflict.message}，请调整后重新生成", 1410, 409)


def next_version(db: Session, user_id: int) -> int:
    # MySQL 当前读，避免长时间生成期间的旧事务快照导致重复版本。
    db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    current = db.scalar(select(Plan.version).where(Plan.user_id == user_id)
                        .order_by(Plan.version.desc()).limit(1).with_for_update())
    return (current or 0) + 1


def save_plan(
    db: Session,
    user: User,
    context: EngineContext,
    result: PlanResult,
    goal: str,
    snapshot_key: str,
    parent_plan_id: int | None = None,
    cancelled_task_ids: list[int] | None = None,
    cancelled_titles: list[str] | None = None,
    keep_active: bool = False,
) -> Plan:
    plan = Plan(
        user_id=user.id,
        horizon_start=context.horizon_start,
        horizon_end=context.horizon_start + timedelta(days=context.horizon_days - 1),
        status=PLAN_DRAFT,
        version=next_version(db, user.id),
        parent_plan_id=parent_plan_id,
        goal=goal,
        summary="",
        metrics={},
    )
    db.add(plan)
    db.flush()  # 先拿到 plan.id，才能建 plan_items

    for item in result.items:
        db.add(
            PlanItem(
                plan_id=plan.id,
                task_id=item.task_id,
                title=item.title,
                start_at=item.start,
                end_at=item.end,
                campus=item.campus,
                locked=False,
                reason=item.reason,
            )
        )

    plan.metrics = {
        **engine_metrics(result),
        "_snapshot": snapshot_key,
        "_source_task_ids": [task.id for task in context.tasks if task.id is not None],
        "keep_active": keep_active,
        "work_limit_min": context.prefs.work_limit_min,
        "_overrides": {
            "wake": context.prefs.wake.isoformat(),
            "sleep": context.prefs.sleep.isoformat(),
            "daily_limit_min": context.prefs.daily_limit_min,
            "work_limit_min": context.prefs.work_limit_min,
            "avoid_noon": context.prefs.avoid_noon,
        },
        "cancelled_task_ids": cancelled_task_ids or [],
        "cancelled_titles": cancelled_titles or [],
        "conflicts": [
            {"kind": conflict.kind, "message": conflict.message}
            for conflict in result.conflicts
        ],
        "notes": result.notes,
        "unplaced": [
            {
                "title": task.title,
                "priority": task.priority,
                "estimate_min": task.estimate_min,
            }
            for task in result.unplaced
        ],
        # 从自然语言里抽出来的新任务：采用计划时要用它建真正的 Task，
        # 所以把原始字段一起存下来，避免"只留标题、丢了截止时间"。
        "extra_tasks": [
            {
                "title": task.title,
                "priority": task.priority,
                "estimate_min": task.estimate_min,
                "deadline": task.deadline.isoformat() if task.deadline else None,
                "earliest_start": task.earliest_start.isoformat()
                if task.earliest_start
                else None,
                "campus": task.campus,
            }
            for task in context.tasks
            if task.id is None
        ],
    }
    db.flush()
    return plan


def _old_mixed_draft(plan: Plan) -> bool:
    """识别以当天为起点的混合草稿，避免部分采用时撤销其他日期的安排。"""
    if plan.status != PLAN_DRAFT or plan.metrics.get("fixed"):
        return False
    if plan.metrics.get("cancelled_task_ids") and "replacement" not in plan.metrics:
        from app.agents import cancellation

        if cancellation.replacement_text(plan.goal):
            return True
    if "work_limit_min" not in plan.metrics:
        from app.agents import cancellation, workload

        if workload.daily_cap(plan.goal) or cancellation.clause(plan.goal):
            return True
    if "keep_active" in plan.metrics:
        return False
    from app.services.appointments import planning_start

    start = planning_start(plan.goal, plan.horizon_start)
    return start is not None and start > plan.horizon_start


def freed_slot(db: Session, plan: Plan) -> dict | None:
    """兼容上版已经确认取消、尚未记录空出时段的计划。"""
    metrics = plan.metrics
    if "freed_slot" in metrics or metrics.get("replacement"):
        return metrics.get("freed_slot")
    ids = metrics.get("cancelled_task_ids", [])
    if not plan.parent_plan_id or not metrics.get("keep_active") or len(ids) != 1:
        return None
    parent = db.get(Plan, plan.parent_plan_id)
    if not parent or parent.user_id != plan.user_id:
        return None
    old = [i for i in parent.items if i.task_id in ids]
    if len(old) != 1:
        return None
    return {"item_id": old[0].id, "start": old[0].start_at.isoformat(timespec="minutes"),
            "end": old[0].end_at.isoformat(timespec="minutes")}


def plan_payload(plan: Plan) -> dict:
    return {
        "id": plan.id,
        "version": plan.version,
        "parent_plan_id": plan.parent_plan_id,
        "status": plan.status,
        "goal": plan.goal,
        "needs_regeneration": _old_mixed_draft(plan),
        "summary": plan.summary,
        "horizon_start": plan.horizon_start.isoformat(),
        "horizon_end": plan.horizon_end.isoformat(),
        "created_at": plan.created_at.isoformat(timespec="minutes") if plan.created_at else None,
        "metrics": {k: v for k, v in (plan.metrics or {}).items() if not k.startswith("_")},
        "warnings": (plan.metrics or {}).get("warnings", []),
        "cancelled": (plan.metrics or {}).get("cancelled_titles", []),
        "items": [
            {
                "id": item.id,
                "task_id": item.task_id,
                "title": item.title,
                "start": item.start_at.isoformat(timespec="minutes"),
                "end": item.end_at.isoformat(timespec="minutes"),
                "campus": item.campus,
                "locked": item.locked,
                "reason": item.reason,
            }
            for item in sorted(plan.items, key=lambda row: row.start_at)
        ],
    }


def lock_user(db: Session, user_id: int) -> None:
    """认证读之后开启独立写事务，串行化任务变更和计划采用。"""
    db.rollback()
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    db.scalar(select(User.id).where(User.id == user_id).with_for_update())


def invalidate_task_drafts(db: Session, user_id: int, task_id: int) -> None:
    """删除前归档受影响的草稿，即使 SQLite 复用编号也不能误用新任务。"""
    linked = Plan.items.any(PlanItem.task_id == task_id)
    drafts = db.execute(
        select(Plan, linked).where(Plan.user_id == user_id, Plan.status == PLAN_DRAFT)
    )
    for draft, has_item in drafts:
        # 若草稿没有来源列表，仍要检查条目，以及仅取消、不产生条目的草稿。
        if has_item or any(task_id in draft.metrics.get(key, []) for key in (
            "_source_task_ids", "reschedule_ids", "cancelled_task_ids",
        )):
            draft.status = PLAN_ARCHIVED
            draft.metrics = {**draft.metrics, "_deleted_task": True}

    # SQLite 未启用外键时也要模拟 ON DELETE SET NULL，保留历史日程内容。
    db.execute(update(PlanItem).where(
        PlanItem.task_id == task_id,
        PlanItem.plan_id.in_(select(Plan.id).where(Plan.user_id == user_id)),
    ).values(task_id=None))


def lock_plan(db: Session, user_id: int, plan_id: int) -> Plan:
    lock_user(db, user_id)
    plan = db.scalar(select(Plan).where(Plan.user_id == user_id, Plan.id == plan_id)
                     .with_for_update())
    if plan is None:
        raise AppError("计划不存在", 1408, 404)
    return plan


def _revalidate(db: Session, user: User, plan: Plan, partial: bool) -> None:
    metrics = plan.metrics or {}
    extras = [
        TaskSpec(None, row["title"], campus=row["campus"])
        for row in metrics.get("extra_tasks", [])
    ]
    days = (plan.horizon_end - plan.horizon_start).days + 1
    if ids := metrics.get("reschedule_ids"):
        from app.services.task_recovery import context_for

        if partial:
            raise AppError("延期和重排需一起确认，请重新选择任务", 1407, 422)
        ctx = context_for(db, user, ids, plan.horizon_start, days, datetime.now())
    else:
        ctx = load_context(db, user, plan.horizon_start,
                       days,
                       extras, parse_origin(plan.goal), keep_active=metrics.get("keep_active", False),
                       released_task_ids=tuple(metrics["cancelled_task_ids"]) if metrics.get("replacement") else (),
                       released_event_id=metrics.get("_cancelled_event", {}).get("id"))
    if metrics.get("_snapshot") != snapshot(db, user, ctx):
        raise AppError("草稿已过期，任务、课表或排程条件可能已变化，请重新生成", 1411, 409)
    overrides = dict(metrics["_overrides"])
    for key in ("wake", "sleep"):
        overrides[key] = time.fromisoformat(overrides[key])
    ctx.prefs = replace(ctx.prefs, **overrides)
    ctx.now = datetime.now()
    items = _planned_items(plan)
    if not items and not metrics.get("cancelled_task_ids") and not metrics.get("_cancelled_event"):
        raise AppError("没有可采用的安排，请调整后重新生成", 1412, 422)
    if any(item.start < ctx.now for item in items):
        raise AppError("部分安排的开始时间已过，请重新生成", 1411, 409)
    prepared = prepare(ctx)
    busy = validation_busy(prepared.base_busy, items, prepared.windows, ctx.prefs.buffer_min)
    result = PlanResult(items=items, rounds=metrics.get("rounds", 0))
    result.unplaced = [TaskSpec(None, **row) for row in metrics.get("unplaced", [])]
    result.conflicts = validate(items, busy, ctx.prefs, prepared.tasks_by_id, result.unplaced)
    ensure_feasible(result.conflicts)
    plan.metrics = {
        **metrics,
        **engine_metrics(result),
        "conflicts": [{"kind": c.kind, "message": c.message} for c in result.conflicts],
    }
    if partial:
        plan.summary = f"已采用 {len(items)} 条安排，共 {result.total_minutes} 分钟。"


def _carry_active_items(db: Session, plan: Plan, previous: Plan, *, skip_items=()) -> None:
    """沿用上一份计划的时段，将原提醒关联到新条目，保持发送状态和时间。"""
    copies = {}
    cancelled = set(plan.metrics.get("cancelled_task_ids", []))
    cancelled.update(plan.metrics.get("reschedule_ids", []))
    for old in previous.items:
        if old.task_id in cancelled or old.id in skip_items:
            continue
        copy = PlanItem(
            task_id=old.task_id, title=old.title, start_at=old.start_at, end_at=old.end_at,
            campus=old.campus, locked=old.locked, reason=old.reason,
        )
        plan.items.append(copy)
        copies[old.id] = copy
    if not copies:
        return
    db.flush()
    for reminder in db.scalars(select(Reminder).where(
        Reminder.user_id == plan.user_id,
        Reminder.plan_item_id.in_(copies),
        Reminder.status == REMINDER_PENDING,
    )):
        reminder.plan_item_id = copies[reminder.plan_item_id].id

    # 生效计划供日历读取全量。规划页仍只回显这一次的新增部分。
    scope = [plan.horizon_start.isoformat(), plan.horizon_end.isoformat()]
    plan.horizon_start = min(plan.horizon_start, min(i.start_at.date() for i in copies.values()))
    plan.horizon_end = max(plan.horizon_end, max(i.end_at.date() for i in copies.values()))
    totals = engine_metrics(PlanResult(items=_planned_items(plan)))
    plan.metrics = {
        **plan.metrics,
        "request_range": scope,
        "retained_item_ids": [item.id for item in copies.values()],
        **{key: totals[key] for key in ("item_count", "total_minutes", "per_day")},
    }


def event_snapshot(event: CalendarEvent) -> dict:
    """记录要替换的日程，确认时另外核对被排程排除的原记录。"""
    return {
        "id": event.id, "title": event.title, "campus": event.campus,
        "start": event.start_at.isoformat(), "end": event.end_at.isoformat(),
        "created_at": event.created_at.isoformat(), "type": event.type,
        "location": event.location, "is_fixed": event.is_fixed,
        "note_hash": sha256(event.note.encode()).hexdigest(),
    }


def cancel_calendar_event(db: Session, user: User, plan: Plan) -> None:
    target = plan.metrics["_cancelled_event"]
    event = db.scalar(select(CalendarEvent).where(
        CalendarEvent.id == target["id"], CalendarEvent.user_id == user.id,
    ).with_for_update().execution_options(populate_existing=True))
    if not event or event_snapshot(event) != target:
        raise AppError("原日程已修改或删除，请重新生成", 1411, 409)
    reminder_service.cancel_for_event(db, event)
    db.delete(event)
    plan.summary = plan.summary.replace("待确认取消", "已取消", 1)


def cancel_tasks(db: Session, user: User, cancelled_ids: list[int]) -> None:
    """与新增事项在同一事务内撤销旧任务和未发提醒。"""
    if not cancelled_ids:
        return
    tasks = db.scalars(select(Task).where(
        Task.user_id == user.id, Task.id.in_(cancelled_ids),
        Task.status.in_([TASK_TODO, TASK_PLANNED]),
    )).all()
    if len(tasks) != len(set(cancelled_ids)):
        raise AppError("原任务状态已变化，请重新生成", 1411, 409)
    for task in tasks:
        task.status = TASK_CANCELLED
        if task.queued:
            task.progress.queued = False
    for reminder in db.scalars(
        select(Reminder).join(PlanItem, Reminder.plan_item_id == PlanItem.id).where(
            Reminder.user_id == user.id, PlanItem.task_id.in_(cancelled_ids),
            Reminder.status == REMINDER_PENDING,
        )
    ):
        reminder.status = REMINDER_CANCELLED


def cancel_for_event(db: Session, user: User, plan: Plan, context: EngineContext) -> None:
    """固定日程由事件表展示。另存移除旧任务后的生效计划，避免日历双显。"""
    previous = latest_plan(db, user, PLAN_ACTIVE)
    ids = plan.metrics["cancelled_task_ids"]
    if not previous or previous.id != plan.parent_plan_id:
        raise AppError("原安排已变化，请重新生成", 1411, 409)
    cancel_tasks(db, user, ids)
    previous.status = PLAN_ARCHIVED
    current = save_plan(
        db, user, context, PlanResult(), plan.goal, plan.metrics["_snapshot"],
        parent_plan_id=previous.id, cancelled_task_ids=ids,
        cancelled_titles=plan.metrics["cancelled_titles"], keep_active=True,
    )
    current.status = PLAN_ACTIVE
    current.summary = plan.summary
    current.metrics = {**current.metrics, "replacement": True}
    _carry_active_items(db, current, previous)
    for draft in db.scalars(select(Plan).where(
        Plan.user_id == user.id, Plan.status == PLAN_DRAFT, Plan.id != plan.id,
    )):
        if not draft.metrics.get("fixed"):
            draft.status = PLAN_ARCHIVED


def apply_plan(
    db: Session,
    user: User,
    plan: Plan,
    item_ids: list[int] | None = None,
) -> dict:
    """用户点"采用"：把草稿变成正式计划，写任务状态、建提醒。

    item_ids 为空表示全部采用；传了列表就只采用这些条目，
    其余条目从草稿里删掉，避免"没选中的安排也进了日历"。
    """
    if plan.metrics.get("_deleted_task"):
        raise AppError("原任务已删除，草稿已失效，请重新生成", 1411, 409)
    all_ids = {item.id for item in plan.items}
    requested_ids = all_ids.difference(plan.metrics.get("retained_item_ids", []))
    if plan.status in (PLAN_ACTIVE, "confirmed") and (
        item_ids is None or set(item_ids) in (all_ids, requested_ids)
    ):
        return {"plan_id": plan.id, "status": plan.status, "created_tasks": 0,
                "reminders": 0, "plan": plan_payload(plan)}
    if plan.status != PLAN_DRAFT:
        raise AppError("这份计划已经处理过了", code=1406, http_status=409)

    from app.services.appointments import confirm, is_fixed

    if plan.metrics.get("fixed"):

        return confirm(db, user, plan, item_ids)
    if is_fixed(plan.goal) and not plan.metrics.get("cancelled_titles"):
        raise AppError("草稿未锁定固定日程，请重新生成", 1411, 409)
    if _old_mixed_draft(plan):
        raise AppError("草稿的排程条件已失效，请重新生成后再采用", 1411, 409)
    all_items = list(plan.items)
    if item_ids is None:
        selected = all_items
    else:
        selected_ids = set(item_ids)
        selected = [item for item in all_items if item.id in selected_ids]
        if len(selected) != len(selected_ids):
            raise AppError("选中了不属于本草稿的安排", 1407, 422)
        if all_items and not selected:
            raise AppError("至少选择一条安排", code=1407, http_status=422)
        # delete-orphan 统一删除未选条目，校验通过前不写库。
        plan.items = selected

    _revalidate(db, user, plan, len(selected) != len(all_items))
    if plan.metrics.get("_cancelled_event"):
        cancel_calendar_event(db, user, plan)
    # 其他草稿的生效计划基线已失效，避免刷新后恢复过期草稿。
    for draft in db.scalars(select(Plan).where(
        Plan.user_id == user.id, Plan.status == PLAN_DRAFT, Plan.id != plan.id,
    )):
        if not draft.metrics.get("fixed"):
            draft.status = PLAN_ARCHIVED

    # 旧计划归档，保证同一时间只有一份 active
    archived = db.scalars(
        select(Plan).where(Plan.user_id == user.id, Plan.status == PLAN_ACTIVE)
    ).all()
    for other in archived:
        other.status = PLAN_ARCHIVED

    # 整体重排才撤销旧提醒。指定日期新增时，已有提醒随原时段一起保留。
    previous = max(archived, key=lambda row: row.id) if archived and plan.metrics.get("keep_active") else None
    if archived and previous is None:
        stale_reminders = db.scalars(
            select(Reminder)
            .join(PlanItem, Reminder.plan_item_id == PlanItem.id)
            .where(
                PlanItem.plan_id.in_([other.id for other in archived]),
                Reminder.status == REMINDER_PENDING,
            )
        ).all()
        for reminder in stale_reminders:
            reminder.status = REMINDER_CANCELLED

    # 这一版明确取消的任务：任务状态置为 cancelled，未发的提醒一并取消
    cancelled_ids = list((plan.metrics or {}).get("cancelled_task_ids") or [])
    cancel_tasks(db, user, cancelled_ids)

    rescheduled = set(plan.metrics.get("reschedule_ids", []))
    if previous and rescheduled:
        from app.services.task_recovery import stop_reminders

        stop_reminders(db, user, [i.id for i in previous.items if i.task_id in rescheduled])

    created_tasks = 0
    # 同一件事被拆成多块时，只建一个任务，把所有块指回它
    ephemeral: dict[str, list] = {}
    for item in selected:
        if item.task_id is None:
            ephemeral.setdefault(item.title, []).append(item)

    extra_meta = {
        row["title"]: row for row in (plan.metrics or {}).get("extra_tasks", [])
    }

    for title, items in ephemeral.items():
        meta = extra_meta.get(title, {})
        deadline = meta.get("deadline")
        earliest_start = meta.get("earliest_start")
        task = Task(
            user_id=user.id,
            title=title,
            note="由助手从自然语言中识别",
            priority=int(meta.get("priority") or 3),
            estimate_min=max(int(meta.get("estimate_min") or 0), sum(item.minutes for item in items)),
            deadline=datetime.fromisoformat(deadline) if deadline else None,
            earliest_start=datetime.fromisoformat(earliest_start) if earliest_start else None,
            campus=meta.get("campus") or items[0].campus,
            status=TASK_PLANNED,
            created_by="agent",
        )
        if limit := plan.metrics.get("work_limit_min"):
            task.ensure_progress().daily_limit_min = limit
        db.add(task)
        db.flush()
        for item in items:
            item.task_id = task.id
        created_tasks += 1

    for item in selected:
        if item.task_id is None:
            continue
        task = db.get(Task, item.task_id)
        if task is not None and (task.id in rescheduled or task.status in (TASK_TODO, TASK_PLANNED)):
            task.status = TASK_PLANNED
            if task.queued:
                task.progress.queued = False
            if task.id in rescheduled:
                boundary = datetime.combine(plan.horizon_start, time.min)
                task.earliest_start = max(task.earliest_start or boundary, boundary)

    # 上一版排过、这一版没排进去的任务退回 todo，避免出现
    # "任务状态是 planned，但当前生效计划里找不到它"的悬空状态。
    active_task_ids = {
        item.task_id for item in selected if item.task_id is not None
    }
    if previous is not None:
        active_task_ids.update(item.task_id for item in previous.items if item.task_id is not None)
    cancelled_set = set(cancelled_ids)
    stale_tasks = db.scalars(
        select(Task).where(Task.user_id == user.id, Task.status == TASK_PLANNED)
    ).all()
    for task in stale_tasks:
        if task.id not in active_task_ids and task.id not in cancelled_set:
            task.status = TASK_TODO

    if cancelled_ids and plan.metrics.get("keep_active"):
        plan.summary = plan.summary.replace("待确认取消", "已取消", 1)
    plan.status = PLAN_ACTIVE
    db.flush()

    reminders = reminder_service.create_for_plan(db, user, plan)
    if previous is not None:
        _carry_active_items(db, plan, previous)
    db.flush()
    payload = plan_payload(plan)
    payload["diff"] = diff_with_parent(db, plan)
    payload["warnings"] = list(dict.fromkeys([
        *plan.metrics.get("warnings", []), *(c["message"] for c in plan.metrics["conflicts"])
    ]))
    db.commit()
    return {
        "plan_id": plan.id,
        "plan": payload,
        "created_tasks": created_tasks,
        "reminders": reminders,
        "status": plan.status,
    }


def discard_plan(db: Session, user: User, plan: Plan) -> None:
    if plan.status != PLAN_DRAFT:
        raise AppError("只有草稿可以放弃", code=1407, http_status=409)
    plan.status = PLAN_ARCHIVED
    db.commit()


def get_plan(db: Session, user: User, plan_id: int) -> Plan:
    plan = db.get(Plan, plan_id)
    if plan is None or plan.user_id != user.id:
        raise AppError("计划不存在", code=1408, http_status=404)
    return plan


def latest_plan(db: Session, user: User, status: str | None = None) -> Plan | None:
    stmt = select(Plan).where(Plan.user_id == user.id)
    if status:
        stmt = stmt.where(Plan.status == status)
    return db.scalars(stmt.order_by(Plan.id.desc()).limit(1)).first()


def previous_active_items(db: Session, user: User) -> list[PlanItem]:
    """上一份已采用的计划条目，用来做"重排前后对比"。"""
    plan = latest_plan(db, user, PLAN_ACTIVE)
    if plan is None:
        return []
    return sorted(plan.items, key=lambda row: row.start_at)


def parent_task_specs(db: Session, user: User, parent_plan_id: int | None) -> list[TaskSpec]:
    """重排时沿用上一版草稿里的任务。

    草稿的计划条目还没有 task_id（采用后才建 Task），所以要结合计划条目和
    metrics.extra_tasks 还原出 TaskSpec；已经有了 task_id 的条目会由
    load_context 从 tasks 表带进来，这里跳过，避免重复排。
    """
    if parent_plan_id is None:
        return []
    plan = db.get(Plan, parent_plan_id)
    if plan is None or plan.user_id != user.id:
        return []

    metrics = plan.metrics or {}
    if metrics.get("fixed") or metrics.get("_deleted_task"):
        return []
    meta = {
        row.get("title"): row
        for row in metrics.get("extra_tasks", [])
        if row.get("title")
    }

    totals: dict[str, int] = {}
    for item in plan.items:
        if item.task_id is not None or item.title not in meta or plan.status != PLAN_DRAFT:
            continue
        totals[item.title] = totals.get(item.title, 0) + item.minutes

    # 上一版没排进去、又是模型拆出来的任务，也一起再试一次
    for row in metrics.get("unplaced", []):
        title = (row.get("title") or "").strip()
        if title and title in meta and title not in totals:
            totals[title] = int(row.get("estimate_min") or 60)

    specs: list[TaskSpec] = []
    for title, minutes in totals.items():
        info = meta.get(title, {})
        deadline = info.get("deadline")
        earliest_start = info.get("earliest_start")
        specs.append(
            TaskSpec(
                id=None,
                title=title,
                priority=int(info.get("priority") or 3),
                estimate_min=int(info.get("estimate_min") or minutes),
                deadline=datetime.fromisoformat(deadline) if deadline else None,
                earliest_start=datetime.fromisoformat(earliest_start)
                if earliest_start
                else None,
                campus=info.get("campus") or "",
            )
        )
    return specs


def week_items(db: Session, user: User, start: datetime, end: datetime) -> list[dict]:
    """当前生效计划里落在某段时间内的条目，供周视图叠加显示。"""
    plan = latest_plan(db, user, PLAN_ACTIVE)
    if plan is None:
        return []
    return [
        {
            "id": item.id,
            "title": item.title,
            "start": item.start_at.isoformat(timespec="minutes"),
            "end": item.end_at.isoformat(timespec="minutes"),
            "campus": item.campus,
            "reason": item.reason,
        }
        for item in plan.items
        if item.start_at < end and item.end_at > start
    ]


def _planned_items(plan: Plan) -> list[PlannedItem]:
    """把库里的一版计划转成引擎的条目，并补上"第几块"。

    `plan_items` 表没存 part，同一条任务被拆成多块时只能按时间顺序补号；
    这样两版之间做差异对比时才能把"第几块"对上。
    """
    counters: dict[tuple, int] = {}
    items: list[PlannedItem] = []
    for row in sorted(plan.items, key=lambda item: item.start_at):
        key = (row.task_id, row.title)
        part = counters.get(key, 0) + 1
        counters[key] = part
        items.append(
            PlannedItem(
                row.task_id,
                row.title,
                row.start_at,
                row.end_at,
                row.campus,
                part=part,
            )
        )
    return items


def diff_with_parent(db: Session, plan: Plan) -> dict | None:
    """和上一份"已采用"的计划对比，给前端做变更高亮。

    用引擎里的 diff 函数，保证"重排前后对比"和命令行演示是同一套逻辑。
    """
    if event := plan.metrics.get("_cancelled_event"):
        removed = PlannedItem(None, event["title"], datetime.fromisoformat(event["start"]),
                              datetime.fromisoformat(event["end"]), event["campus"])
        retained = set(plan.metrics.get("retained_item_ids", []))
        added = [PlannedItem(i.task_id, i.title, i.start_at, i.end_at, i.campus)
                 for i in plan.items if i.id not in retained]
        return engine_diff([removed], added)
    if plan.parent_plan_id is None:
        return None
    parent = db.get(Plan, plan.parent_plan_id)
    if parent is None:
        return None

    if plan.status == PLAN_DRAFT and plan.metrics.get("keep_active") and parent.status == PLAN_ACTIVE:
        # 草稿只展示本次新增部分，保留的日程不应出现在“移走”列表中。
        cancelled = set(plan.metrics.get("cancelled_task_ids", []))
        cancelled.update(plan.metrics.get("reschedule_ids", []))
        removed = [item for item in _planned_items(parent) if item.task_id in cancelled]
        return engine_diff(removed, _planned_items(plan))
    return engine_diff(_planned_items(parent), _planned_items(plan))
