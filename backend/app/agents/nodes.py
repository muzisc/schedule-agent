"""本文件实现 8 个节点，另两个节点 fixed 和 cancel 由专门模块处理。

router、planner 和 narrator 根据场景使用规则或模型接口，离线时使用 mock。
scheduler、validator 和 repairer 调用排程引擎，persist 负责保存草稿。
"""

import difflib
import logging
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.agents import cancellation, workload
from app.agents.llm.base import LLMError
from app.agents.prompts import NARRATOR_SYSTEM, PLANNER_SYSTEM, ROUTER_SYSTEM
from app.agents.schemas import NarratorOut, PlannerOut, RouterOut
from app.agents.state import PlanState, RunDeps
from app.core.constants import NAMED_CAMPUSES, PLAN_ACTIVE, PLAN_DRAFT, TASK_TODO
from app.models.task import Task
from app.services import (
    appointments,
    knowledge_service,
    memory_service,
    planning_service,
    qa_service,
)
from app.services.planning_engine import (
    TaskSpec,
    assign,
    check,
    fix,
    free_slots,
    metrics,
    prepare,
)
from app.services.planning_engine.validate import HARD_KINDS

logger = logging.getLogger(__name__)


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", ""))
    except ValueError:
        return None


def _is_same_task(new_title: str, old_title: str) -> bool:
    """判断两条是不是同一件事：包含关系够用，不够再用相似度兜底。"""
    if new_title in old_title or old_title in new_title:
        return True
    return difflib.SequenceMatcher(None, new_title, old_title).ratio() >= 0.7


def _relax_preferences(prefs, goal: str):
    """把"太满了""别排晚上"这类口语，翻译成具体的偏好调整。"""
    changes = {}
    if any(word in goal for word in ("太满", "太紧", "少一点", "轻松")):
        changes["daily_limit_min"] = max(120, int(prefs.daily_limit_min * 0.7))
    if any(word in goal for word in ("晚上", "别排晚", "早点睡")):
        changes["sleep"] = time(21, 30)
    if any(word in goal for word in ("太早", "睡懒觉", "早上别")):
        changes["wake"] = time(9, 0)
    if any(word in goal for word in ("中午", "午休", "午觉")):
        changes["avoid_noon"] = True

    # "每天最多两小时"这种明确数字优先于"太满"的经验系数
    if limit := workload.daily_cap(goal):
        changes["daily_limit_min"] = min(900, limit)
    return replace(prefs, **changes) if changes else prefs


# ---------------------------------------------------------------- router
def router(deps: RunDeps, state: PlanState) -> dict:
    goal = state["goal"]
    seq = deps.recorder.begin("router", f"判断意图：{goal[:30]}")

    if appointments.EVENT.search(goal) and appointments.QUESTION.search(goal):
        deps.recorder.end(seq, "router", "查询日程或班次，不创建安排", tool_name="rules")
        return {"intent": "query"}
    if cancellation.reuse_slot(goal) or (not state.get("parent_plan_id") and cancellation.clause(goal)):
        deps.recorder.end(seq, "router", "核对原时段和新安排", tool_name="rules")
        return {"intent": "cancel"}
    if appointments.is_fixed(goal):
        deps.recorder.end(seq, "router", "固定日程，按原时间安排，不拆分任务", tool_name="rules")
        return {"intent": "fixed"}

    # 带着上一版计划来的一定是"提意见重排"，不用再花一次模型调用猜意图
    if state.get("parent_plan_id") is not None:
        deps.recorder.end(
            seq,
            "router",
            "重排请求：沿用上一版任务，只调整约束",
            tool_name="rules",
        )
        return {"intent": "replan"}

    try:
        llm = deps.provider.json(
            system=ROUTER_SYSTEM.format(today=datetime.now().strftime("%Y-%m-%d %H:%M")),
            user=goal,
            schema=RouterOut,
            purpose="router",
            context={"goal": goal},
        )
    except LLMError as exc:
        deps.recorder.fail(seq, "router", str(exc))
        return {"intent": "plan"}  # 降级：按最常见的意图继续

    deps.prompt_tokens += llm.prompt_tokens
    deps.completion_tokens += llm.completion_tokens
    intent = llm.data.get("intent", "plan")
    deps.recorder.end(
        seq,
        "router",
        f"意图：{intent}（{llm.data.get('reason', '')[:40]}）",
        tool_name="llm",
        tool_result={"intent": intent},
    )
    return {"intent": intent}


# --------------------------------------------------------------- responder
def responder(deps: RunDeps, state: PlanState) -> dict:
    """query / chat：直接查结构化数据回答，不走 planner/scheduler。

    这一类问题（"今天还有哪些课""下一班校车"）的答案都在课表、班车表和
    校历里，让模型或排程引擎去处理反而会把问题当成一件待办。
    """
    seq = deps.recorder.begin("responder", "查课表/班车/日程并回答")

    payload = qa_service.answer(deps.db, deps.user, state["goal"])
    deps.recorder.end(
        seq,
        "responder",
        payload["answer"][:60],
        tool_name="qa_service",
        tool_result={
            "kind": payload.get("kind"),
            "citations": payload.get("citations", []),
        },
    )
    return {
        "answer_payload": payload,
        "citations": payload.get("citations") or [],
    }


# ---------------------------------------------------------------- planner
def _task_campus(goal: str, title: str, suggested: str, *, single: bool) -> str:
    """只采纳用户原话中出现的校区，避免模型把记忆中的地点带入新任务。"""
    if re.search(r"确认|查询|预订|预约|查阅|购票", title):
        return ""
    origin = planning_service.parse_origin(goal)
    named = {
        alias: campus for alias, campus in planning_service.CAMPUS_ALIASES.items()
        if alias in goal and campus != origin
    }
    for alias, campus in named.items():
        if alias in title:
            return campus
    if single and len(named) == 1:
        alias, campus = next(iter(named.items()))
        if re.search(rf"(?:去|到|在|前往)\s*(?:国际)?{alias}", goal):
            return campus
    suggested = planning_service.CAMPUS_ALIASES.get(suggested, suggested)
    return suggested if suggested in named.values() else ""


def _timed_visit(goal: str, today: date) -> tuple[str, datetime] | None:
    """识别“明天上午10点去某地”这种单次出行，供模型漏抽或漏填时间时使用。"""
    text = re.sub(r"\s+", "", goal).rstrip("。！")
    day = appointments.DAY.match(text)
    if not day:
        return None
    clock = appointments.CLOCK.match(text, day.end())
    if not clock or not (clock[1] or int(appointments.number(clock[2])) >= 12 or day[0] == "今晚"):
        return None
    action = re.fullmatch(r"(?:我?[要想])?(再?去[\w·-]{1,30})", text[clock.end():])
    if not action or re.search(r"然后|再去.+再去|小时|分钟|取消|改到|不要", action[1]):
        return None
    when = appointments.planning_start(text, today)
    if not when:
        return None
    try:
        point = appointments.clock(clock, when, "今晚" if day[0] == "今晚" else None)
    except ValueError:
        return None
    return action[1].removeprefix("再"), point


def _same_occurrence(title: str, start: datetime, other_title: str, other_start: datetime | None) -> bool:
    """指定时刻时按实际日期和分钟判断，不能用标题相似度合并两次活动。"""
    return (
        other_start is not None
        and start.replace(second=0, microsecond=0) == other_start.replace(second=0, microsecond=0)
        and title.strip().removeprefix("去") == other_title.strip().removeprefix("去")
    )


def planner(deps: RunDeps, state: PlanState) -> dict:
    goal = state["goal"]
    seq = deps.recorder.begin("planner", "拆解任务并估计耗时")

    # 重排时用户说的话是"意见"（太满了/别排晚上），不是新任务，别去抽任务
    if state.get("intent") == "replan":
        deps.recorder.end(
            seq,
            "planner",
            "重排请求：沿用已有待办，只调整排程约束",
            tool_name="rules",
        )
        return {"new_specs": []}

    existing = deps.db.scalars(
        select(Task).where(Task.user_id == deps.user.id, Task.status == TASK_TODO)
    ).all()
    now = datetime.now()
    requested_date = appointments.planning_start(goal, now.date())
    start = requested_date or now.date()
    active = planning_service.previous_active_items(deps.db, deps.user) if requested_date else []
    active_ids = {item.task_id for item in active}
    # 与排程引擎一致：已经在生效计划里的条目以实际时段为准，即使任务又标为了待办。
    existing = [task for task in existing if task.id not in active_ids
                and (task.deadline is None or task.deadline >= now)]
    # 钟点请求先完整抽取，再由下方按时间去重，不能让模型提前按名称过滤。
    timed = appointments.CLOCK.search(re.sub(r"\s+", "", goal))
    existing_titles = [] if timed else [task.title for task in existing]
    weekdays = {(start.weekday() + i) % 7 for i in range(deps.horizon_days)}
    memories = memory_service.search(deps.db, deps.user.id, goal, top_k=3, weekdays=weekdays)
    snippets = knowledge_service.search(deps.db, goal, top_k=2)
    # 记录"这些记忆被用过"，前端能看到命中次数
    memory_service.touch(deps.db, [item["id"] for item in memories])

    context_text = [
        f"用户的话：{goal}",
        "已有待办：" + ("、".join(existing_titles) if existing_titles else "（无）"),
        "相关记忆：" + ("；".join(item["content"] for item in memories) or "（无）"),
        "相关规则：" + (knowledge_service.context_for_prompt(snippets)),
    ]

    try:
        llm = deps.provider.json(
            system=PLANNER_SYSTEM.format(
                campuses="、".join(NAMED_CAMPUSES),
                existing="、".join(existing_titles) or "（无）",
                today=now.strftime("%Y-%m-%d %H:%M") + " 周" + "一二三四五六日"[now.weekday()],
            ),
            user="\n".join(context_text),
            schema=PlannerOut,
            purpose="planner",
            context={"goal": goal, "existing_titles": existing_titles},
        )
    except LLMError as exc:
        deps.recorder.fail(seq, "planner", str(exc))
        return {"new_specs": [], "citations": memory_service.as_texts(memories)}

    deps.prompt_tokens += llm.prompt_tokens
    deps.completion_tokens += llm.completion_tokens

    specs: list[TaskSpec] = []
    drafts = workload.normalize(goal, llm.data.get("tasks", []))
    visit = _timed_visit(goal, now.date())
    if visit and len(drafts) <= 1:
        title, point = visit
        draft = drafts[0] if drafts else {}
        drafts = [{**draft, "title": title, "earliest_start": point, "deadline": None}]
    duplicates = []
    for draft in drafts:
        title = (draft.get("title") or "").strip()
        if not title:
            continue
        earliest = _parse_dt(draft.get("earliest_start"))
        if earliest is not None:
            if any(_same_occurrence(title, earliest, i.title, i.start_at) for i in active):
                duplicates.append(f"{earliest:%m月%d日 %H:%M} 已安排「{title}」，不再重复添加。")
                continue
            if any(_same_occurrence(title, earliest, t.title, t.earliest_start)
                   for t in [*existing, *specs]):
                continue
        elif any(_is_same_task(title, task.title) for task in existing):
            continue
        deadline = _parse_dt(draft.get("deadline"))
        # “下周三前”截止到周三零点，不能借用周三白天补足工时。
        due = re.search(r"下(?:周|星期)[一二三四五六日天](?=之?前(?!往))", goal)
        if due and len(drafts) == 1 and workload.daily_cap(goal):
            deadline = datetime.combine(appointments.event_date(due[0], now.date()), time.min)
        if earliest and deadline and deadline <= earliest:
            # "五点去"被模型误填成"五点前完成"时，以开始时间为准
            deadline = None
        specs.append(
            TaskSpec(
                id=None,
                title=title[:120],
                priority=int(draft.get("priority") or 3),
                estimate_min=int(draft.get("estimate_min") or 60),
                deadline=deadline,
                earliest_start=earliest,
                campus=_task_campus(
                    goal, title, (draft.get("campus") or "").strip(), single=len(drafts) == 1
                ),
            )
        )

    if duplicates and not specs:
        message = " ".join(dict.fromkeys(duplicates))
        deps.recorder.end(seq, "planner", message, tool_name="rules")
        return {"answer_payload": {"kind": "duplicate", "answer": message}}
    reply = (llm.data.get("reply") or "").strip()
    deps.recorder.end(
        seq,
        "planner",
        f"识别到 {len(specs)} 件新任务：{'、'.join(s.title for s in specs) or '无'}",
        tool_name="llm",
        tool_result={"tasks": [
            {
                "title": s.title, "estimate_min": s.estimate_min, "campus": s.campus,
                "earliest_start": s.earliest_start.isoformat() if s.earliest_start else None,
            }
            for s in specs
        ]},
    )
    return {
        "new_specs": specs,
        "citations": memory_service.as_texts(memories),
        "notes": ([reply] if reply else []) + state.get("notes", []),
    }


# -------------------------------------------------------------- scheduler
def _assigned_items(result, task: TaskSpec) -> list:
    if task.id is not None:
        return [item for item in result.items if item.task_id == task.id]
    return [
        item
        for item in result.items
        if item.task_id is None and item.title == task.title
    ]


CANCEL_WORDS = ("取消", "删掉", "删除", "去掉", "不要", "别安排", "不去了", "不用了")
CANCEL_NOISE = (
    "明天",
    "后天",
    "今天",
    "今晚",
    "上午",
    "下午",
    "中午",
    "晚上",
    "计划",
    "任务",
    "安排",
    "这个",
    "那个",
    "一下",
    "请",
    "帮我",
    "把",
    "的",
    "了",
    "吧",
    "去",
    "到",
)


def _cancel_target(goal: str) -> str:
    """从"取消明天去D3的计划"里抽出要取消的对象：D3。"""
    if not any(word in goal for word in CANCEL_WORDS):
        return ""
    text = goal
    for word in sorted((*CANCEL_WORDS, *CANCEL_NOISE), key=len, reverse=True):
        text = text.replace(word, " ")
    return "".join(text.split())


def _cancel_matches(task: TaskSpec, target: str) -> bool:
    return bool(target) and (target in task.title or task.title in target)


def _requested_time_warnings(context, prepared, result) -> list[str]:
    """用户指定了"几点去"、但排出来的时间被推后时，给出冲突和可选时间。"""
    warnings: list[str] = []
    for task in context.tasks:
        requested = task.earliest_start
        if requested is None:
            continue
        items = _assigned_items(result, task)
        first = min(items, key=lambda item: item.start, default=None)
        if first and first.start <= requested + timedelta(minutes=5):
            continue

        blocker = None
        for block in prepared.base_busy:
            if (block.kind in ("course", "event", "commute")
                    and block.start < requested + timedelta(minutes=task.estimate_min)
                    and requested < block.end):
                blocker = block
                break

        if first is None and blocker is None:
            continue
        slots = free_slots(
            prepared.base_busy,
            [requested.date()],
            context.prefs,
            min_minutes=max(task.estimate_min, 25),
        )
        before = [(start, end) for start, end in slots if end <= requested]
        after = [(start, end) for start, end in slots if start >= requested]
        options: list[datetime] = []
        if before:
            # 冲突前最后一个放得下的位置：从区间末尾往回推，而不是直接取区间起点
            slot_start, slot_end = max(before, key=lambda pair: pair[1])
            candidate = slot_end - timedelta(minutes=task.estimate_min)
            candidate -= timedelta(
                minutes=candidate.minute % 5,
                seconds=candidate.second,
                microseconds=candidate.microsecond,
            )
            if candidate >= slot_start and candidate > datetime.now():
                options.append(candidate)
        if after:
            slot_start, _ = min(after, key=lambda pair: pair[0])
            options.append(slot_start)
        option_text = " 或 ".join(
            dict.fromkeys(f"{option:%H:%M}" for option in options)
        )

        message = f"你希望 {requested:%m-%d %H:%M} 安排「{task.title}」"
        if blocker is not None:
            message += f"，但该时段与「{blocker.title}」冲突"
        if first is None:
            message += "，未排入"
        elif first.start.date() == requested.date():
            message += f"，已排到 {first.start:%H:%M}"
        else:
            message += f"，这天没有空档，已排到 {first.start:%m-%d %H:%M}"
        if option_text:
            message += f"；可选 {option_text}"
        else:
            message += "，可在规划页调整时间"
        warnings.append(message + "。")
    return warnings


def scheduler(deps: RunDeps, state: PlanState) -> dict:
    goal = state["goal"]
    seq = deps.recorder.begin("scheduler", "按优先级和空档排时间")

    # 重排时把上一版草稿里的任务带进来（已落库的任务由 load_context 带，不会重复）
    parent_id = state.get("parent_plan_id")
    if parent_id is None and state.get("intent") == "replan":
        latest = planning_service.latest_plan(
            deps.db, deps.user, PLAN_DRAFT
        ) or planning_service.latest_plan(deps.db, deps.user, PLAN_ACTIVE)
        if latest is not None:
            parent_id = latest.id
    parent_specs = planning_service.parent_task_specs(deps.db, deps.user, parent_id)
    today = date.today()
    # 在指定日期新增安排时，原日程只占用时段，不参与本轮重排。
    start = appointments.planning_start(goal, today) if state.get("intent") == "plan" else None
    work_limit = workload.daily_cap(goal)
    keep_active = start is not None or (bool(work_limit) and state.get("intent") == "plan")
    if parent_id and state.get("intent") == "replan":
        parent = planning_service.get_plan(deps.db, deps.user, parent_id)
        if parent.status == PLAN_DRAFT and parent.metrics.get("keep_active"):
            work_limit = work_limit or parent.metrics.get("work_limit_min")
            start = max(today, parent.horizon_start)
            keep_active = True
    origin_campus = planning_service.parse_origin(goal)
    context = planning_service.load_context(
        deps.db,
        deps.user,
        horizon_start=start or today,
        horizon_days=deps.horizon_days,
        extra_tasks=(state.get("new_specs") or []) + parent_specs,
        origin_campus=origin_campus,
        keep_active=keep_active,
    )

    snapshot = planning_service.snapshot(deps.db, deps.user, context)
    if work_limit:
        # 约束只对本次工作生效。保留原计划及个人设置中的全日上限。
        context.prefs = replace(context.prefs, work_limit_min=work_limit)
        if keep_active and any(t.id is None for t in context.tasks):
            context.tasks = [t for t in context.tasks if t.id is None]
    notes = list(state.get("notes", []))
    if origin_campus:
        notes.append(f"按你指定的出发校区：{origin_campus}")
    planning_warnings: list[str] = []
    overdue_count = planning_service.overdue_task_count(deps.db, deps.user)
    if overdue_count:
        planning_warnings.append(
            f"有 {overdue_count} 条已逾期任务没有参与本次排程，请先处理或修改截止时间。"
        )

    cancelled: list[TaskSpec] = []
    cancel_warnings: list[str] = []
    if state.get("intent") == "replan" and any(word in goal for word in CANCEL_WORDS):
        target = _cancel_target(goal)
        if not target:
            cancel_warnings.append("没听出要取消哪一条，请在句子里带上任务名")
        else:
            matches = [task for task in context.tasks if _cancel_matches(task, target)]
            if matches:
                cancelled = matches
                cancelled_ids = {id(task) for task in matches}
                context.tasks = [
                    task for task in context.tasks if id(task) not in cancelled_ids
                ]
                notes.append("已取消：" + "、".join(task.title for task in matches))
            else:
                cancel_warnings.append(f"没找到与「{target}」匹配的任务，没有取消")

    applied: list[str] = []
    if state.get("intent") == "replan":
        before = context.prefs
        context.prefs = _relax_preferences(context.prefs, goal)
        if work_limit and keep_active:
            context.prefs = replace(context.prefs, daily_limit_min=before.daily_limit_min)
        if context.prefs.daily_limit_min != before.daily_limit_min:
            applied.append(f"单日上限 {context.prefs.daily_limit_min} 分钟")
        if (context.prefs.wake, context.prefs.sleep) != (before.wake, before.sleep):
            applied.append(f"作息 {context.prefs.wake:%H:%M}-{context.prefs.sleep:%H:%M}")
        if context.prefs.avoid_noon and not before.avoid_noon:
            applied.append("中午 12:00-14:00 留空")
        if applied:
            notes.append("按你的要求：" + "、".join(applied))

    prepared = prepare(context)
    result = assign(context, prepared)
    soft_warnings = (
        _requested_time_warnings(context, prepared, result)
        + planning_warnings
        + cancel_warnings
    )

    if cancelled:
        summary = "已取消：" + "、".join(task.title for task in cancelled)
    else:
        summary = f"排出 {len(result.items)} 段安排，{len(result.unplaced)} 件事暂时排不进去"
    if applied:
        summary += f"（{'、'.join(applied)}）"
    deps.recorder.end(
        seq,
        "scheduler",
        summary,
        tool_name="planning_engine",
        tool_args={
            "tasks": len(context.tasks),
            "days": context.horizon_days,
            "bus_legs": len(context.buses),
        },
        tool_result={
            "items": len(result.items),
            "unplaced": [task.title for task in result.unplaced],
        },
    )
    return {
        "snapshot": snapshot,
        "keep_active": keep_active,
        "context": context,
        "prepared": prepared,
        "result": result,
        "notes": notes,
        "soft_warnings": soft_warnings,
        "parent_plan_id": parent_id,
        "cancelled_task_ids": [task.id for task in cancelled if task.id is not None],
        "cancelled_titles": [task.title for task in cancelled],
    }


# -------------------------------------------------------------- validator
def validator(deps: RunDeps, state: PlanState) -> dict:
    seq = deps.recorder.begin("validator", "检查时间冲突与约束")

    context = state["context"]
    prepared = state["prepared"]
    result = state["result"]
    conflicts = check(context, prepared, result)
    result.conflicts = conflicts

    hard = [conflict for conflict in conflicts if conflict.kind in HARD_KINDS]
    deps.recorder.end(
        seq,
        "validator",
        f"发现 {len(conflicts)} 个问题，其中 {len(hard)} 个必须处理",
        tool_name="rules",
        tool_result={"conflicts": [conflict.message for conflict in conflicts[:5]]},
    )
    return {
        "result": result,
        "has_hard": bool(hard),
        "warnings": [conflict.message for conflict in conflicts],
    }


# --------------------------------------------------------------- repairer
def repairer(deps: RunDeps, state: PlanState) -> dict:
    seq = deps.recorder.begin("repairer", "挪动/拆分冲突的条目")

    context = state["context"]
    prepared = state["prepared"]
    result = fix(context, prepared, state["result"])
    planning_service.ensure_feasible(result.conflicts)

    deps.recorder.end(
        seq,
        "repairer",
        f"修复 {result.rounds} 轮，剩余 {len(result.conflicts)} 个问题",
        tool_name="rules",
        tool_result={"rounds": result.rounds, "notes": result.notes},
    )
    return {
        "result": result,
        "warnings": [conflict.message for conflict in result.conflicts],
    }


# --------------------------------------------------------------- narrator
def narrator(deps: RunDeps, state: PlanState) -> dict:
    seq = deps.recorder.begin("narrator", "把计划翻译成人话")

    result = state["result"]
    items = [
        {
            "title": item.title,
            "start": item.start.isoformat(timespec="minutes"),
            "end": item.end.isoformat(timespec="minutes"),
            "minutes": item.minutes,
            "campus": item.campus,
            "reason": item.reason,
        }
        for item in result.items
    ]
    conflicts = [conflict.message for conflict in result.conflicts]
    memory_texts = state.get("citations") or []
    soft_warnings = state.get("soft_warnings") or []

    # 指定日期的一次活动用实际时段说明，避免把搜索范围说成活动的持续天数。
    limit = state["context"].prefs.work_limit_min
    if limit or deps.horizon_days == 1 or (state.get("keep_active") and len(items) == 1):
        day = result.items[0].start.date() if items else state["context"].horizon_start
        label = f"{day.month} 月 {day.day} 日（周{'一二三四五六日'[day.weekday()]}）"
        if limit:
            total = sum(task.estimate_min for task in state["context"].tasks)
            days = len({item.start.date() for item in result.items})
            summary = (
                f"每天最多 {limit} 分钟，已在 {days} 天内安排 {result.total_minutes} 分钟"
                f"（共需 {total} 分钟）。"
            )
            if total > result.total_minutes:
                summary += f"还有 {total - result.total_minutes} 分钟未排入，请延长规划范围或调整截止时间。"
        elif len(items) == 1:
            item = result.items[0]
            summary = f"{label} {item.start:%H:%M}–{item.end:%H:%M} {item.title}，共 {item.minutes} 分钟。"
        elif items:
            summary = f"{label}安排了 {len(items)} 段任务，共 {result.total_minutes} 分钟。"
        else:
            summary = f"{label}没有排入任务。"
        if result.unplaced and not limit:
            summary += f"有 {len(result.unplaced)} 件任务未排入，原因见下方提示。"
        warnings = list(dict.fromkeys([*soft_warnings, *conflicts]))
        deps.recorder.end(
            seq, "narrator", summary[:60], tool_name="rules",
            tool_result={"warnings": warnings, "citations": []},
        )
        return {"explanation": summary, "warnings": warnings, "citations": []}

    user_message = "\n".join(
        [
            f"规划范围：从 {state['context'].horizon_start} 起 {deps.horizon_days} 天",
            "计划条目：",
            *[f"- {item['start'][:16].replace('T', ' ')} {item['title']}（{item['minutes']}分钟）" for item in items],
            "",
            "冲突/未排入：" + ("；".join(conflicts) if conflicts else "无"),
            "未排入任务：" + ("、".join(task.title for task in result.unplaced) or "无"),
            "用户偏好：" + ("；".join(memory_texts) if memory_texts else "无"),
            f"统计：{metrics(result)}",
        ]
    )

    try:
        llm = deps.provider.json(
            system=NARRATOR_SYSTEM,
            user=user_message,
            schema=NarratorOut,
            purpose="narrator",
            context={
                "items": items,
                "conflicts": [{"message": message} for message in conflicts],
                "memory": memory_texts,
            },
        )
        deps.prompt_tokens += llm.prompt_tokens
        deps.completion_tokens += llm.completion_tokens
        summary = llm.data.get("summary") or ""
        warnings = list(
            dict.fromkeys([*soft_warnings, *(llm.data.get("warnings") or [])])
        )
        citations = [text for text in llm.data.get("citations") or [] if text in memory_texts]
    except LLMError as exc:
        # 解释失败不影响计划本身，给一个模板兜底
        logger.warning("解释生成失败，使用模板：%s", exc)
        summary = (
            f"已排出 {len(items)} 段安排，共 {result.total_minutes // 60} 小时 "
            f"{result.total_minutes % 60} 分钟。"
        )
        warnings = list(dict.fromkeys([*soft_warnings, *conflicts]))
        citations = memory_texts

    deps.recorder.end(
        seq,
        "narrator",
        summary[:60] or "已生成解释",
        tool_name="llm",
        tool_result={"warnings": warnings, "citations": citations},
    )
    return {
        "explanation": summary,
        "warnings": warnings,
        "citations": citations,
    }


# ---------------------------------------------------------------- persist
def persist(deps: RunDeps, state: PlanState) -> dict:
    seq = deps.recorder.begin("persist", "保存为草稿计划")

    parent_id = state.get("parent_plan_id")
    if parent_id is None and state["intent"] != "fixed":
        previous = planning_service.latest_plan(deps.db, deps.user, PLAN_ACTIVE)
        parent_id = previous.id if previous else None
    plan = planning_service.save_plan(
        deps.db,
        deps.user,
        state["context"],
        state["result"],
        state["goal"],
        parent_plan_id=parent_id,
        snapshot_key=state["snapshot"],
        keep_active=state.get("keep_active", False),
        cancelled_task_ids=state.get("cancelled_task_ids") or [],
        cancelled_titles=state.get("cancelled_titles") or [],
    )
    if state.get("keep_active"):
        plan.metrics = {**plan.metrics, "warnings": state["warnings"]}
    if state.get("cancelled_event"):
        plan.metrics = {**plan.metrics, "_cancelled_event": state["cancelled_event"]}
    if state.get("cancelled_titles") or state.get("replacement"):
        plan.metrics = {**plan.metrics, "replacement": bool(state.get("replacement")),
                        "freed_slot": state.get("freed_slot")}
    if state["intent"] == "fixed":
        plan.metrics = {**plan.metrics, "fixed": True, "warnings": state["warnings"]}
        for item in plan.items:
            item.locked = True
    plan.summary = state.get("explanation", "")
    deps.db.flush()

    deps.recorder.end(
        seq,
        "persist",
        f"生成计划 v{plan.version}，共 {len(plan.items)} 条",
        tool_name="database",
        tool_result={"plan_id": plan.id, "version": plan.version},
    )
    return {"plan_id": plan.id}
