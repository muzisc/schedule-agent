"""按实际日历时段生成取消草稿，确认前不改任务、计划或提醒。"""

import re
from datetime import date, datetime

from sqlalchemy import select

from app.agents.state import PlanState, RunDeps
from app.core.constants import PLAN_ACTIVE, TASK_PLANNED, TASK_TODO
from app.models.course import CalendarEvent
from app.models.task import Task
from app.services import appointments
from app.services import planning_service as plans
from app.services.planning_engine import PlannedItem, PlanResult, TaskSpec
from app.services.planning_engine.engine import prepare
from app.services.planning_engine.validate import HARD_KINDS, validate

_MARKER = re.compile(r"取消|删掉|删除|去掉|不去|不用去|不参加|不再去")
_REASON = re.compile(r"[，,。；;！!]|因为|临时有|改为|改成|换成|改去|换去|改做")


def clause(goal: str) -> str:
    """只提取取消动作所在的分句，防止把原因中的会议当作取消对象。"""
    for part in _REASON.split(re.sub(r"\s+", "", goal)):
        if _MARKER.search(part) and not re.search(
            r"别取消|不要取消|不取消|怎么取消|能否取消|去不了吗", part
        ):
            return part
    change = re.match(
        r"^(?:请)?(?:帮我)?把(.+?)(?:改成|改为|换成)", re.sub(r"\s+", "", goal)
    )
    return change[1] if change else ""


def _name(text: str) -> str:
    text = _ABSOLUTE.sub("", text)
    text = appointments.DAY.sub("", text)
    text = appointments.CLOCK.sub("", text)
    text = _MARKER.sub("", text)
    text = re.sub(
        r"^(?:请|帮我|我|把|想|要|将|的|这个|那个|上午|下午|晚上|中午|早上|去|到|一下)+",
        "",
        text,
    )
    return re.sub(r"(?:的计划|的安排|的任务|计划|安排|一下|了|吧|的)+$", "", text)


_REUSE = re.compile(
    r"^(?:在|用)?(?:刚刚?|之前)?取消的(?:那个)?时段(?:里)?(?:安排|添加|加上)?(.+)$"
)
_CHANGE = re.compile(
    r"(?:改成|改为|换成|改做|改去|换去|替换为|改安排|再安排|改约|换到|改到)"
)
_DURATION = re.compile(
    r"(?:持续|用时|时长|大约|大概|预计)?(?:半个?小时|(?:\d+\.?\d*|[一二两三四五六七八九十]+)个?半?(?:小时半?|分钟))"
)
_ABSOLUTE = re.compile(r"(?<![:：\d])(?:\d{4}[-年])?\d{1,2}[-月]\d{1,2}日?(?![:：\d])")


def reuse_slot(goal: str):
    return _REUSE.match(goal.strip())


def replacement_text(goal: str) -> str:
    """只提取明确的替代活动，普通取消原因如“有事、下雨”不建任务。"""
    text = re.sub(r"\s+", "", goal).strip("，,。！!")
    target = clause(text)
    if not target:
        return ""
    tail = text.partition(target)[2].lstrip("，,。；;")
    if change := _CHANGE.search(tail):
        prefix = "去" if change[0].endswith("去") else ""
        return prefix + tail[change.end() :]
    if re.search(
        r"不用安排|不想|不需要|不再|取消|没[有了]|不去|不参加|不打算|别安排", tail
    ):
        return ""
    if appointments.EVENT.search(tail) or re.match(
        r"^(?:我|请|帮我|临时|现在|打算|准备|要|想|得|需要|决定|打算去)*(?:去|安排|加上|添加|复习|写|看书|学习|打球|跑步|参加|做)",
        tail,
    ):
        return tail
    return ""


def _new_slot(text, original, today):
    """显式新日期、钟点和时长分别覆盖原安排。"""
    day = appointments.event_date(text, today) or original.start_at.date()
    cleaned = appointments.DAY.sub("", _ABSOLUTE.sub("", text))
    cleaned = cleaned.replace("半个小时", "半小时")
    clocks = list(appointments.CLOCK.finditer(cleaned))
    if not clocks or (
        len(clocks) == 1 and re.search(r"到|至", cleaned[: clocks[0].start()])
    ):
        cleaned = f"{original.start_at:%H:%M}" + cleaned
    elif not clocks[0][1] and "今晚" in text:
        cleaned = cleaned[: clocks[0].start()] + "晚上" + cleaned[clocks[0].start() :]
    if (
        original.start_at.hour >= 12
        and "今晚" not in text
        and len(clocks) == 1
        and not clocks[0][1]
        and "点" in clocks[0][0]
    ):
        cleaned = cleaned.replace(clocks[0][0], "下午" + clocks[0][0], 1)
    start, end = appointments.timing(f"{day.isoformat()} {cleaned}", today)
    if end is None:
        end = start + (original.end_at - original.start_at)
    if end.date() != start.date() or end <= start:
        raise ValueError
    return start, end


def _title(text):
    text = appointments.DAY.sub("", _ABSOLUTE.sub("", text))
    text = _DURATION.sub("", text)
    text = re.sub(r"(?:到|至|[-~—])?(?:" + appointments.CLOCK.pattern + ")", "", text)
    text = re.sub(
        r"^(?:我|请|帮我|要|想|打算|准备去|临时|需要|得|安排|添加|加上|换成|改成|，|,)+",
        "",
        text,
    )
    return text.strip("，,。！!；;吧 ")


def _replacement(deps, text, original, today, *, cancel=True):
    """在腾出的时段试排。遇到冲突直接返回提示，绝不单独提交取消。"""
    try:
        start, end = _new_slot(text, original, today)
    except (ValueError, OverflowError):
        return appointments.answer("请核对新事项的日期、开始时间和时长，日历未改动。")
    event = isinstance(original, CalendarEvent)
    released = original.task_id if cancel and not event else None
    released_event_id = original.id if cancel and event else None
    if appointments.is_fixed(text):
        data = appointments.build(
            deps.db,
            deps.user,
            text,
            1,
            slot=(start, end),
            released_task_id=released,
            released_event_id=released_event_id,
        )
        if "answer_payload" not in data:
            data["intent"] = "fixed"
            data["keep_active"] = True
        return data

    title = _title(text)
    if (
        not title
        or len(title) > 120
        or re.search(r"然后|再去|取消|不去|不要|[，,；;]", title)
    ):
        return appointments.answer(
            "请说明一个新事项，例如「改成去图书馆，持续45分钟」。"
        )
    campus = next((v for k, v in plans.CAMPUS_ALIASES.items() if k in text), "")
    task = TaskSpec(
        None,
        title,
        estimate_min=int((end - start).total_seconds() // 60),
        earliest_start=start,
        # 替换时段的结束时间不等于用户设定的任务截止时间。
        deadline=None,
        campus=campus,
    )
    ctx = plans.load_context(
        deps.db,
        deps.user,
        start.date(),
        1,
        [task],
        plans.parse_origin(text),
        keep_active=True,
        released_task_ids=(released,) if released else (),
        released_event_id=released_event_id,
    )
    if start <= datetime.now():
        return appointments.answer(
            "这个时段已经开始，请指定新的开始时间，日历未改动。", "blocked"
        )
    if ctx.prefs.requires_commute(campus):
        return appointments.answer(
            "新事项需要跨校区通勤，请单独规划出行，日历未改动。", "blocked"
        )
    item = PlannedItem(None, title, start, end, campus, "按指定时段安排")
    prepared = prepare(ctx)
    conflicts = validate([item], prepared.base_busy, ctx.prefs, prepared.tasks_by_id)
    for conflict in conflicts:
        if conflict.kind in HARD_KINDS:
            return appointments.answer(
                conflict.message + "，请调整新事项时间，日历未改动。", "blocked"
            )
    return {
        "context": ctx,
        "snapshot": plans.snapshot(deps.db, deps.user, ctx),
        "result": PlanResult(items=[item]),
        "keep_active": True,
        "warnings": [],
        "explanation": f"{start:%m月%d日 %H:%M}–{end:%H:%M} {title}。",
    }


def propose(deps: RunDeps, state: PlanState) -> dict:
    seq = deps.recorder.begin("scheduler", "按日期、时间和名称查找要取消的安排")
    goal = state["goal"]
    text = clause(goal)
    name = _name(text)
    today = date.today()

    def clarify(message):
        deps.recorder.end(seq, "scheduler", message, tool_name="rules")
        return {
            "answer_payload": {
                "kind": "clarify",
                "answer": message,
                "warnings": [message],
            }
        }

    active = plans.latest_plan(deps.db, deps.user, PLAN_ACTIVE)

    def replace_item(original, new_text, cancel=True):
        data = _replacement(deps, new_text, original, today, cancel=cancel)
        if "answer_payload" in data:
            message = data["answer_payload"]["answer"]
            deps.recorder.end(seq, "scheduler", message, tool_name="rules")
            return data
        prefix = (
            f"待确认取消「{original.start_at:%m月%d日 %H:%M} {original.title}」，并安排"
            if cancel
            else "安排"
        )
        event = isinstance(original, CalendarEvent)
        data.update(
            parent_plan_id=active.id if active else None,
            replacement=True,
            explanation=prefix + data["explanation"],
            cancelled_task_ids=[original.task_id] if cancel and not event else [],
            cancelled_event=plans.event_snapshot(original) if cancel and event else {},
            cancelled_titles=[original.title] if cancel else [],
            citations=[],
        )
        if (
            not appointments.CLOCK.search(new_text)
            or not _DURATION.search(new_text)
            and len(appointments.CLOCK.findall(new_text)) < 2
        ):
            data["warnings"].append("未指定的开始时间或时长沿用原安排，请核对后确认。")
        deps.recorder.end(seq, "scheduler", data["explanation"], tool_name="rules")
        return data

    if reuse := reuse_slot(goal):
        slot = plans.freed_slot(deps.db, active) if active else None
        if (
            not active
            or not slot
            or (state.get("parent_plan_id") and state["parent_plan_id"] != active.id)
        ):
            return clarify("没有可直接沿用的取消时段，请给出新事项的日期和时间。")
        if slot.get("event_id"):
            # 会议已删除。只沿用确认时记录的起止时间，不再删除任何记录。
            original = CalendarEvent(
                start_at=datetime.fromisoformat(slot["start"]),
                end_at=datetime.fromisoformat(slot["end"]),
            )
            return replace_item(original, reuse[1], cancel=False)
        if not active.parent_plan_id:
            return clarify("找不到原时段，请指定日期和时间。")
        parent = plans.get_plan(deps.db, deps.user, active.parent_plan_id)
        original = next(
            (i for i in parent.items if i.id == slot["item_id"]),
            None,
        )
        if not original:
            return clarify("原时段已变化，请指定日期和时间。")
        return replace_item(original, reuse[1], cancel=False)

    if not name:
        return clarify("请说明要取消哪一项，例如「取消今天下午四点去体育馆的安排」。")
    try:
        day = appointments.event_date(text, today)
        match = appointments.CLOCK.search(text)
        at = (
            appointments.clock(
                match, day or today, "今晚" if "今晚" in text else None
            ).time()
            if match
            else None
        )
    except ValueError:
        return clarify("日期或时间无效，请核对要取消的安排。")

    items = active.items if active else []
    tasks = deps.db.scalars(
        select(Task).where(
            Task.user_id == deps.user.id, Task.status.in_([TASK_TODO, TASK_PLANNED])
        )
    ).all()
    times = {}
    for item in items:
        if item.task_id is not None:
            times.setdefault(item.task_id, []).append(item.start_at)

    def compatible(start):
        if day and (not start or start.date() != day):
            return False
        if at:
            return (
                start is not None
                and start.time().replace(second=0, microsecond=0) == at
            )
        if "上午" in text or "早上" in text:
            return start is not None and start.hour < 12
        if "下午" in text:
            return start is not None and 12 <= start.hour < 18
        if "晚上" in text or "今晚" in text:
            return start is not None and start.hour >= 18
        return True

    def normalized(title):
        return (
            title.removeprefix("去").replace("参加会议", "会议").replace("开会", "会议")
        )

    search = normalized(name)
    candidates = []
    for task in tasks:
        if search not in normalized(task.title):
            continue
        starts = times.get(task.id, [task.earliest_start])
        matching = [start for start in starts if compatible(start)]
        if matching:
            candidates.append((task, matching, starts))
    # 固定日程保存在 calendar_events，没有 task_id，也可能还没有生效待办计划。
    events = select(CalendarEvent).where(CalendarEvent.user_id == deps.user.id)
    if day:
        events = events.where(
            CalendarEvent.start_at >= datetime.combine(day, datetime.min.time()),
            CalendarEvent.start_at <= datetime.combine(day, datetime.max.time()),
        )
    for event in deps.db.scalars(events.order_by(CalendarEvent.start_at)):
        if search in normalized(event.title) and compatible(event.start_at):
            candidates.append((event, [event.start_at], [event.start_at]))
    exact = [row for row in candidates if normalized(row[0].title) == search]
    candidates = exact or candidates
    if not candidates:
        return clarify(f"没找到符合条件的「{name}」，没有改动其他安排。")
    if len(candidates) > 1:
        options = "、".join(
            f"{t.title} {dt:%m月%d日 %H:%M}" if dt else t.title
            for t, matches, _ in candidates
            for dt in matches
        )
        return clarify(
            f"找到多个安排（{options}），请补充日期和时间，确认要取消哪一次。"
        )

    task, matches, starts = candidates[0]
    if len(matches) != len(starts):
        return clarify("该任务分成了多个时段。请明确是否要取消整个任务，当前未作更改。")
    start = matches[0]
    label = f"{start:%m月%d日 %H:%M} {task.title}" if start else task.title
    event = isinstance(task, CalendarEvent)
    original = (
        task
        if event
        else (
            next((item for item in items if item.task_id == task.id), None)
            if len(starts) == 1
            else None
        )
    )
    if new_text := replacement_text(goal):
        if not original:
            return clarify("原任务没有唯一的日历时段，请指定要替换的安排。")
        return replace_item(original, new_text)
    context = plans.load_context(
        deps.db,
        deps.user,
        start.date() if start else day or today,
        1,
        keep_active=True,
        released_event_id=task.id if event else None,
    )
    warnings = []
    summary = f"待确认取消「{label}」，其他安排和提醒保持不变。"
    deps.recorder.end(
        seq,
        "scheduler",
        summary,
        tool_name="rules",
        tool_result={
            ("event_id" if event else "task_id"): task.id,
            "starts": [s.isoformat() for s in starts if s],
        },
    )
    return {
        "parent_plan_id": active.id if active else None,
        "context": context,
        "snapshot": plans.snapshot(deps.db, deps.user, context),
        "result": PlanResult(),
        "keep_active": True,
        "freed_slot": {
            ("event_id" if event else "item_id"): original.id,
            "start": original.start_at.isoformat(timespec="minutes"),
            "end": original.end_at.isoformat(timespec="minutes"),
        }
        if original
        else {},
        "cancelled_task_ids": [] if event else [task.id],
        "cancelled_event": plans.event_snapshot(task) if event else {},
        "cancelled_titles": [task.title],
        "explanation": summary,
        "warnings": warnings,
        "citations": [],
    }
