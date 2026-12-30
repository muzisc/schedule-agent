"""排程引擎主流程。

分成四个可单独调用的阶段，方便 Agent 图逐个节点展示、也方便测试：

    prepare()  → 占用集合 + 校车窗口
    assign()   → 两段式分配（先跨校区，再普通任务）
    check()    → 冲突检测
    fix()      → 最多 3 轮修复（含最后的降级）

`generate()` 是这四步的组合，命令行演示和单测用它就够。
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time

from app.services.planning_engine.assign import assign_all
from app.services.planning_engine.repair import repair
from app.services.planning_engine.slots import (
    commute_for_events,
    cross_campus_windows,
    day_range,
    event_blocks,
    expand_courses,
    merge,
    noon_blocks,
    sleep_blocks,
)
from app.services.planning_engine.types import (
    BusLeg,
    BusyBlock,
    Conflict,
    CourseSpec,
    EventSpec,
    PlannedItem,
    PlanResult,
    Preferences,
    TaskSpec,
)
from app.services.planning_engine.validate import HARD_KINDS, validate


@dataclass
class EngineContext:
    """一次规划需要的全部输入。由 services/planning_service.py 从数据库装配。"""

    horizon_start: date
    horizon_days: int
    prefs: Preferences
    courses: list[CourseSpec] = field(default_factory=list)
    events: list[EventSpec] = field(default_factory=list)
    buses: list[BusLeg] = field(default_factory=list)
    tasks: list[TaskSpec] = field(default_factory=list)
    # 当前时刻。默认取系统时间；测试传固定值就能得到确定结果。
    now: datetime | None = None

    @property
    def days(self) -> list[date]:
        return day_range(self.horizon_start, self.horizon_days)


@dataclass
class Prepared:
    """prepare() 的产物：这段时间里哪些时段不可用。"""

    # base_busy 不含"本次排出来的条目和它们用掉的车程"，
    # 修复阶段要基于它每轮重算，避免旧通勤块残留。
    base_busy: list[BusyBlock]
    busy: list[BusyBlock]
    windows: dict[date, list]
    tasks_by_id: dict[int, TaskSpec]


def prepare(ctx: EngineContext) -> Prepared:
    """组装占用集合：睡眠 + 课程 + 固定日程 + 去外校区的通勤 + 已经过去的时间。"""
    days = ctx.days
    busy: list[BusyBlock] = []
    for day in days:
        busy.extend(sleep_blocks(day, ctx.prefs))
        busy.extend(noon_blocks(day, ctx.prefs))
    busy.extend(expand_courses(ctx.courses, days, ctx.prefs.semester_start))
    busy.extend(event_blocks(ctx.events, days))
    busy.extend(commute_for_events(ctx.events, ctx.buses, ctx.prefs, days))

    # 今天已经过去的时段不能再排任务，否则会出现"下午 5 点还在安排早上 8 点"的荒唐计划
    now = ctx.now or datetime.now()
    if days and now.date() in days:
        busy.append(
            BusyBlock(
                start=datetime.combine(now.date(), time.min),
                end=now,
                title="已经过去的时间",
                kind="past",
            )
        )

    return Prepared(
        base_busy=merge(busy),
        busy=merge(busy),
        windows=build_windows(days, ctx.tasks, ctx.buses, ctx.prefs),
        tasks_by_id={task.id: task for task in ctx.tasks if task.id is not None},
    )


def build_windows(
    days: list[date], tasks: list[TaskSpec], buses: list[BusLeg], prefs: Preferences
) -> dict[date, list]:
    """异校区任务可用的"校车窗口"，按天归组。"""
    campi = {task.campus for task in tasks if prefs.requires_commute(task.campus)}
    windows: dict[date, list] = {}
    for day in days:
        for campus in campi:
            for window in cross_campus_windows(
                day, buses, prefs.home_campus, campus, prefs.buffer_min
            ):
                windows.setdefault(day, []).append(window)
    return windows


def assign(ctx: EngineContext, prepared: Prepared) -> PlanResult:
    """两段式分配，得到初始方案（还没做冲突修复）。"""
    items, unplaced, commute_used = assign_all(
        ctx.tasks, prepared.busy, ctx.days, ctx.prefs, prepared.windows
    )
    # 跨校区任务用掉的车程要并进占用，后面修复和校验都用这份
    prepared.busy = merge(prepared.busy + commute_used)
    return PlanResult(items=items, unplaced=unplaced, notes=[], rounds=0)


def check(ctx: EngineContext, prepared: Prepared, result: PlanResult) -> list[Conflict]:
    return validate(
        result.items,
        prepared.busy,
        ctx.prefs,
        prepared.tasks_by_id,
        result.unplaced,
    )


def fix(
    ctx: EngineContext, prepared: Prepared, result: PlanResult, max_rounds: int = 3
) -> PlanResult:
    """修复会改动 result 并再次校验，返回修复后的结果。"""
    return repair(
        result,
        prepared.base_busy,
        ctx.prefs,
        prepared.tasks_by_id,
        ctx.days,
        prepared.windows,
        max_rounds=max_rounds,
    )


def generate(ctx: EngineContext, max_rounds: int = 3) -> PlanResult:
    """一步到位：准备 → 分配 → 检测 → 修复。单测和命令行演示用这个。"""
    prepared = prepare(ctx)
    result = assign(ctx, prepared)
    result.conflicts = check(ctx, prepared, result)
    cross_tasks = [
        task for task in ctx.tasks
        if ctx.prefs.requires_commute(task.campus)
    ]
    if cross_tasks and not prepared.windows:
        result.notes.append(
            f"有 {len(cross_tasks)} 件事要去别的校区，但这几天没有可用校车，暂时没排"
        )

    if any(conflict.kind in HARD_KINDS for conflict in result.conflicts):
        result = fix(ctx, prepared, result, max_rounds)
    return result


def metrics(result: PlanResult) -> dict:
    """给前端和报告用的指标。"""
    per_day: dict[str, int] = {}
    for item in result.items:
        key = item.start.strftime("%Y-%m-%d")
        per_day[key] = per_day.get(key, 0) + item.minutes

    hard = sum(1 for conflict in result.conflicts if conflict.kind in HARD_KINDS)
    return {
        "item_count": len(result.items),
        "total_minutes": result.total_minutes,
        "unplaced_count": len(result.unplaced),
        "conflict_count": len(result.conflicts),
        "hard_conflict_count": hard,
        "rounds": result.rounds,
        "per_day": per_day,
    }


def _describe(item: PlannedItem) -> dict:
    return {
        "task_id": item.task_id,
        "title": item.title,
        "part": item.part,
        "parts": item.parts,
        "start": item.start.isoformat(timespec="minutes"),
        "end": item.end.isoformat(timespec="minutes"),
        "minutes": item.minutes,
        "campus": item.campus,
    }


def diff(old_items: list[PlannedItem], new_items: list[PlannedItem]) -> dict:
    """对比两版计划。

    先按 (task_id, part) / (标题, 开始时间) 精确匹配；草稿里的条目还没有
    task_id，再按 (标题, 第几块) 兜底匹配一次，这样"只挪了时间"会被认成
    moved，而不是"新增 + 移走"。
    """

    def exact_key(item: PlannedItem) -> tuple:
        if item.task_id is not None:
            return (item.task_id, item.part)
        return (item.title, item.start.isoformat())

    old_by_key = {exact_key(item): item for item in old_items}
    new_by_key = {exact_key(item): item for item in new_items}

    moved: list[dict] = []
    resized: list[dict] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()

    def describe_move(item: PlannedItem, previous: PlannedItem) -> None:
        moved.append(
            {
                **_describe(item),
                "old_start": previous.start.isoformat(timespec="minutes"),
                "old_end": previous.end.isoformat(timespec="minutes"),
            }
        )
        if item.minutes != previous.minutes:
            resized.append(_describe(item))

    for key, item in new_by_key.items():
        previous = old_by_key.get(key)
        if previous is None:
            continue
        matched_old.add(id(previous))
        matched_new.add(id(item))
        if item.start != previous.start or item.end != previous.end:
            describe_move(item, previous)

    # 兜底匹配：只对没有 task_id 的草稿条目生效
    old_left = [item for item in old_items if id(item) not in matched_old]
    for item in new_items:
        if id(item) in matched_new or item.task_id is not None:
            continue
        for previous in old_left:
            if id(previous) in matched_old or previous.task_id is not None:
                continue
            if previous.title != item.title or previous.part != item.part:
                continue
            matched_old.add(id(previous))
            matched_new.add(id(item))
            if item.start != previous.start or item.end != previous.end:
                describe_move(item, previous)
            break

    added = [_describe(item) for item in new_items if id(item) not in matched_new]
    removed = [_describe(item) for item in old_items if id(item) not in matched_old]

    if not added and not removed and not moved:
        summary = "没有需要调整的地方"
    else:
        summary = (
            f"新增 {len(added)} 条，移走 {len(removed)} 条，"
            f"调整了 {len(moved)} 条的时间"
        )

    return {
        "added": added,
        "removed": removed,
        "moved": moved,
        "resized": resized,
        "summary": summary,
    }
