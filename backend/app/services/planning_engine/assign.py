"""把任务塞进空闲区间。

两条关键规则：
1. **长任务拆块**：先按每日预算分组，再均分成每块不超过 90 分钟的普通工作时段；
2. **跨校区优先**：异校区任务只能在"校车窗口"里做，所以先排它们，
   排完把通勤时间也占掉，剩下的时间再排本校任务。

对外主要用 `assign_all`：一次跑完两段式分配。
`assign_tasks` / `assign_cross_campus` 是它的两段，单独暴露是为了好单测。
"""

from dataclasses import replace
from datetime import date, datetime, timedelta
from math import ceil

from app.core.constants import NAMED_CAMPUSES
from app.services.planning_engine.slots import MIN_SLICE_MIN, free_slots, merge
from app.services.planning_engine.types import (
    BusLeg,
    BusyBlock,
    PlannedItem,
    Preferences,
    TaskSpec,
)

MAX_CHUNK_MIN = 90  # 单块最长时间


def split_task(task: TaskSpec, daily_limit_min: int | None = None) -> list[int]:
    """先按日预算分配，再将每天的工作等分为不超过 90 分钟的时段。"""
    remaining = task.estimate_min
    limit = min(daily_limit_min or remaining, task.daily_limit_min or remaining)
    chunks = []
    while remaining > 0:
        budget = min(remaining, limit)
        count = ceil(budget / MAX_CHUNK_MIN)
        base, extra = divmod(budget, count)
        chunks.extend([base] * (count - extra) + [base + 1] * extra)
        remaining -= budget
    return chunks


def sort_tasks(tasks: list[TaskSpec]) -> list[TaskSpec]:
    """先看是否指定日期，再按最迟完成时间、优先级和预计时长排序。"""
    return sorted(
        tasks,
        key=lambda task: (
            task.requested_day is None,
            task.latest_finish is None,
            task.latest_finish or datetime.max,
            -task.priority,
            -task.estimate_min,
        ),
    )


def round_up(moment: datetime, minutes: int = 5) -> datetime:
    """对齐到 5 分钟，计划表看起来才整齐。"""
    discard = timedelta(
        minutes=moment.minute % minutes,
        seconds=moment.second,
        microseconds=moment.microsecond,
    )
    return moment - discard + (timedelta(minutes=minutes) if discard else timedelta())


def _find_slot(
    intervals: list[list[datetime]],
    minutes: int,
    earliest: datetime | None,
    deadline: datetime | None,
    usage: dict[date, int],
    daily_limit_min: int,
    task_usage: dict[date, int],
    task_limit: int | None,
) -> datetime | None:
    """在空闲区间里找第一个放得下的位置。放不下返回 None。"""
    for interval in intervals:
        slot_start, slot_end = interval
        candidate = round_up(max(slot_start, earliest)) if earliest else round_up(slot_start)
        if candidate < slot_start or (slot_end - candidate).total_seconds() // 60 < minutes:
            continue
        if deadline is not None and candidate + timedelta(minutes=minutes) > deadline:
            continue
        day = candidate.date()
        if usage.get(day, 0) + minutes > daily_limit_min:
            continue
        if task_limit and task_usage.get(day, 0) + minutes > task_limit:
            continue
        return candidate
    return None


def _consume(
    intervals: list[list[datetime]], start: datetime, end: datetime, buffer_min: int
) -> None:
    """把刚用掉的时间（含前后缓冲）从空闲区间里挖掉。"""
    used_start = start - timedelta(minutes=buffer_min)
    used_end = end + timedelta(minutes=buffer_min)
    kept: list[list[datetime]] = []
    for slot_start, slot_end in intervals:
        if used_end <= slot_start or used_start >= slot_end:
            kept.append([slot_start, slot_end])
            continue
        if used_start > slot_start:
            kept.append([slot_start, used_start])
        if used_end < slot_end:
            kept.append([used_end, slot_end])
    intervals[:] = kept


def _reason(task: TaskSpec) -> str:
    parts = [f"优先级 P{task.priority}"]
    if task.deadline is not None:
        parts.append(f"截止 {task.deadline:%m-%d %H:%M} 前完成")
    if task.campus in NAMED_CAMPUSES:
        parts.append(f"在{task.campus}完成")
    parts.append("已避开课程与通勤")
    return "；".join(parts)


def assign_tasks(
    tasks: list[TaskSpec],
    intervals: list[tuple[datetime, datetime]],
    buffer_min: int,
    daily_limit_min: int,
    usage: dict[date, int] | None = None,
) -> tuple[list[PlannedItem], list[TaskSpec]]:
    """普通任务分配。返回 (安排好的条目, 没排进去的任务)。"""
    mutable = [[start, end] for start, end in intervals]
    usage = usage if usage is not None else {}

    items: list[PlannedItem] = []
    unplaced: list[TaskSpec] = []

    for task in sort_tasks(tasks):
        chunks = split_task(task, daily_limit_min)
        task_usage = {}
        placed_chunks = 0
        for index, minutes in enumerate(chunks, start=1):
            start = _find_slot(
                mutable, minutes, task.earliest_start, task.latest_finish, usage, daily_limit_min,
                task_usage, task.daily_limit_min,
            )
            if start is None:
                break
            end = start + timedelta(minutes=minutes)
            items.append(
                PlannedItem(
                    task_id=task.id,
                    title=task.title,
                    start=start,
                    end=end,
                    campus=task.campus,
                    reason=_reason(task),
                    part=index if len(chunks) > 1 else 1,
                    parts=len(chunks),
                )
            )
            usage[start.date()] = usage.get(start.date(), 0) + minutes
            task_usage[start.date()] = task_usage.get(start.date(), 0) + minutes
            placed_chunks += 1
            _consume(mutable, start, end, buffer_min)

        if placed_chunks < len(chunks):
            unplaced.append(replace(task, estimate_min=sum(chunks[placed_chunks:])))
            if placed_chunks:  # 部分排入：标出来，用户能看出只排了一半
                for item in items[-placed_chunks:]:
                    item.reason = "只排进一部分，剩余时间不够"

    return items, unplaced


def assign_cross_campus(
    tasks: list[TaskSpec],
    windows: dict[date, list[tuple[datetime, datetime, BusLeg, BusLeg]]],
    buffer_min: int,
    usage: dict[date, int],
    daily_limit_min: int,
) -> tuple[list[PlannedItem], list[TaskSpec], list[BusyBlock]]:
    """异校区任务：只在"到站后 → 返程前"的窗口里排，并占掉通勤时间。

    返回第三项是这次真正用到的通勤占用，调用方要把它并进占用集合。

    注意：同一天可能有多个跨校区任务（比如先去天目湖、再去明故宫），
    它们会抢同一条时间线，所以要维护一个 occupied 集合，
    后放的条目必须避开前面已经用掉的车程和工作时间。
    """
    remaining: list[TaskSpec] = []
    items: list[PlannedItem] = []
    commute: list[BusyBlock] = []
    occupied: list[tuple[datetime, datetime]] = []

    def free_of(start: datetime, end: datetime) -> bool:
        return all(end <= busy_start or start >= busy_end for busy_start, busy_end in occupied)

    for task in sort_tasks(tasks):
        chunks = split_task(task, daily_limit_min)
        placed = 0
        for day in sorted(windows):
            if placed >= len(chunks):
                break
            for window_start, window_end, out_leg, back_leg, campus in windows[day]:
                if placed >= len(chunks):
                    break
                if campus != task.campus:
                    continue  # 只用自己的目标校区的窗口
                minutes = chunks[placed]
                start = round_up(window_start)
                if start + timedelta(minutes=minutes) > window_end:
                    continue
                if task.earliest_start and start < task.earliest_start:
                    continue
                end = start + timedelta(minutes=minutes)
                if task.latest_finish and end > task.latest_finish:
                    continue
                if usage.get(day, 0) + minutes > daily_limit_min:
                    continue

                away_start = datetime.combine(day, out_leg.depart)
                away_end = datetime.combine(day, back_leg.arrive)
                if not (free_of(start, end) and free_of(away_start, away_end)):
                    continue

                # 从去程发车到返程抵达都记为外出占用，
                # 同日其他跨校区任务必须避开整段车程及办事时间。
                occupied.extend([(start, end), (away_start, away_end)])
                items.append(
                    PlannedItem(
                        task_id=task.id,
                        title=task.title,
                        start=start,
                        end=end,
                        campus=task.campus,
                        reason=(
                            f"跨校区：坐 {out_leg.depart:%H:%M} 校车到{task.campus}，"
                            f"{back_leg.depart:%H:%M} 返程"
                        ),
                        part=placed + 1,
                        parts=len(chunks),
                    )
                )
                usage[day] = usage.get(day, 0) + minutes
                placed += 1

                commute.append(
                    BusyBlock(
                        away_start,
                        away_end,
                        f"跨校区外出（{task.campus}）",
                        "away",
                        task.campus,
                    )
                )
                break  # 这个窗口用完就换下一个任务

        if placed < len(chunks):
            remaining.append(replace(task, estimate_min=sum(chunks[placed:])))

    return items, remaining, commute


def clip_windows(
    windows: dict[date, list[tuple[datetime, datetime, BusLeg, BusLeg]]],
    free: list[tuple[datetime, datetime]],
    busy: list[BusyBlock],
) -> dict[date, list[tuple[datetime, datetime, BusLeg, BusLeg]]]:
    """校车窗口要过两道筛子：
    1. 办事的窗口必须落在真实空闲区间里（否则会压着课）；
    2. 整段外出时间（发车 → 返程到站）不能和课程、日程、别的外出重叠
       ——人不能一边上课一边坐校车。
    """
    result: dict[date, list[tuple[datetime, datetime, BusLeg, BusLeg, str]]] = {}
    for day, day_windows in windows.items():
        for window_start, window_end, out_leg, back_leg, campus in day_windows:
            away_start = datetime.combine(day, out_leg.depart)
            away_end = datetime.combine(day, back_leg.arrive)
            if any(block.overlaps(away_start, away_end) for block in busy):
                continue
            for free_start, free_end in free:
                start = max(window_start, free_start)
                end = min(window_end, free_end)
                if (end - start).total_seconds() // 60 < MIN_SLICE_MIN:
                    continue
                result.setdefault(day, []).append((start, end, out_leg, back_leg, campus))
    return result


def assign_all(
    tasks: list[TaskSpec],
    busy: list[BusyBlock],
    days: list[date],
    prefs: Preferences,
    windows: dict[date, list[tuple[datetime, datetime, BusLeg, BusLeg]]],
    usage: dict[date, int] | None = None,
) -> tuple[list[PlannedItem], list[TaskSpec], list[BusyBlock]]:
    """两段式分配：先跨校区，再普通任务。初次排程和冲突修复都走这里。"""
    usage = usage if usage is not None else {}

    # 已有安排占用全日总预算。仅在剩余总预算小于新增工作上限时扣减差额。
    limit = prefs.new_daily_limit
    for key, minutes in prefs.reserved_minutes:
        day = date.fromisoformat(key)
        available = max(0, prefs.daily_limit_min - minutes)
        usage[day] = usage.get(day, 0) + max(0, limit - available)

    cross_tasks = [task for task in tasks if prefs.requires_commute(task.campus)]
    normal_tasks = [task for task in tasks if not prefs.requires_commute(task.campus)]

    # 窗口里可能压着课，先和空闲区间求交，并排除外出时间与课程/其他外出重叠的窗口
    free_base = free_slots(busy, days, prefs)
    windows = clip_windows(windows, free_base, busy)

    cross_items, cross_rest, commute = assign_cross_campus(
        cross_tasks, windows, prefs.buffer_min, usage, limit
    )

    busy_with_cross = merge(
        busy
        + commute
        + [
            BusyBlock(
                item.start - timedelta(minutes=prefs.buffer_min),
                item.end + timedelta(minutes=prefs.buffer_min),
                item.title,
                "plan",
                item.campus,
            )
            for item in cross_items
        ]
    )
    free = free_slots(
        busy_with_cross, days, prefs, min_minutes=prefs.focus_block_min
    )
    normal_items, normal_unplaced = assign_tasks(
        normal_tasks,
        free,
        prefs.buffer_min,
        limit,
        usage,
    )

    # 跨校区任务没排进窗口就明确留在待排池，绝不回退成"随便找个地方做"——
    # 那样会排出"人在将军路却要在明故宫办事"的假计划。
    items = sorted(cross_items + normal_items, key=lambda item: item.start)
    unplaced = cross_rest + normal_unplaced
    return items, unplaced, commute
