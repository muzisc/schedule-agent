"""冲突检测。

分成"硬冲突"（必须处理）和"软冲突"（提示用户）：
- 硬：时间重叠、压到课程/通勤、单日超载、截止前做不完、跨校区没窗口
- 软：两件事之间缓冲不足

每条冲突都带一句人话，Narrator 会把它们组织成解释。
"""

from collections import defaultdict
from datetime import date
from itertools import pairwise

from app.services.planning_engine.types import (
    BusyBlock,
    Conflict,
    PlannedItem,
    Preferences,
    TaskSpec,
)

HARD_KINDS = {"overlap", "busy_overlap", "daily_load", "deadline_miss", "unplaced"}


def validate(
    items: list[PlannedItem],
    busy: list[BusyBlock],
    prefs: Preferences,
    tasks_by_id: dict[int, TaskSpec],
    unplaced: list[TaskSpec] | None = None,
) -> list[Conflict]:
    conflicts: list[Conflict] = []
    ordered = sorted(enumerate(items), key=lambda pair: pair[1].start)

    # 1) 任务之间重叠
    for (prev_index, prev), (current_index, current) in pairwise(ordered):
        if current.start < prev.end:
            conflicts.append(
                Conflict(
                    kind="overlap",
                    message=f"「{prev.title}」和「{current.title}」时间重叠",
                    item_indexes=(prev_index, current_index),
                )
            )

    # 2) 压到课程 / 通勤 / 睡眠
    for index, item in enumerate(items):
        for block in busy:
            # 同一校区的"外出时段"是这条任务本身待的地方，不算冲突；
            # 别的校区的外出时段才是真冲突（人不可能同时在两个校区）。
            if block.kind == "away" and block.campus == item.campus:
                continue
            if block.overlaps(item.start, item.end):
                conflicts.append(
                    Conflict(
                        kind="busy_overlap",
                        message=f"「{item.title}」压到了「{block.title}」",
                        item_indexes=(index,),
                    )
                )
                break

    # 3) 单日超载
    per_day: dict[date, int] = defaultdict(int)
    task_minutes = defaultdict(int)
    for item in items:
        per_day[item.start.date()] += item.minutes
        if item.task_id is not None:
            task_minutes[item.task_id, item.start.date()] += item.minutes
    for (task_id, day), minutes in task_minutes.items():
        task = tasks_by_id.get(task_id)
        if task and task.daily_limit_min and minutes > task.daily_limit_min:
            conflicts.append(Conflict(
                kind="daily_load", task_ids=(task_id,),
                message=f"「{task.title}」在 {day:%m-%d} 超过每天 {task.daily_limit_min} 分钟上限",
            ))
    reserved = dict(prefs.reserved_minutes)
    for day, minutes in per_day.items():
        if prefs.work_limit_min and minutes > prefs.work_limit_min:
            conflicts.append(Conflict(
                kind="daily_load",
                message=f"{day:%m-%d} 新增 {minutes} 分钟，超过本次每日上限 {prefs.work_limit_min} 分钟",
            ))
        minutes += reserved.get(day.isoformat(), 0)
        if minutes > prefs.daily_limit_min:
            conflicts.append(
                Conflict(
                    kind="daily_load",
                    message=f"{day:%m-%d} 排了 {minutes} 分钟，超过单日上限 {prefs.daily_limit_min} 分钟",
                )
            )

    # 4) 截止时间
    for index, item in enumerate(items):
        if item.task_id is None:
            continue
        task = tasks_by_id.get(item.task_id)
        if task is not None and task.deadline is not None and item.end > task.deadline:
            conflicts.append(
                Conflict(
                    kind="deadline_miss",
                    message=f"「{item.title}」排到 {item.end:%m-%d %H:%M}，晚于截止时间",
                    item_indexes=(index,),
                    task_ids=(item.task_id,),
                )
            )

    # 5) 缓冲不足（软冲突，允许保留但要提示）
    for (prev_index, prev), (current_index, current) in pairwise(ordered):
        if prev.end.date() != current.start.date():
            continue
        gap = int((current.start - prev.end).total_seconds() // 60)
        if 0 <= gap < prefs.buffer_min:
            conflicts.append(
                Conflict(
                    kind="buffer",
                    message=f"「{prev.title}」和「{current.title}」之间只剩 {gap} 分钟缓冲",
                    item_indexes=(prev_index, current_index),
                )
            )

    # 6) 记录完全未排入的任务或部分排入后的剩余工作量
    for task in unplaced or []:
        reason = (
            f"未找到同时满足任务时间和{task.campus}往返校车要求的时段"
            if prefs.requires_commute(task.campus)
            else "所选日期内没有满足时间和时长要求的空档"
        )
        if task.requested_day and not prefs.requires_commute(task.campus):
            reason = f"{task.requested_day:%m月%d日}没有满足要求的空档，未自动顺延到其他日期"
        conflicts.append(
            Conflict(
                kind="unplaced",
                message=f"「{task.title}」未排入，{reason}",
                task_ids=(task.id,) if task.id else (),
            )
        )

    return _dedupe(conflicts)


def _dedupe(conflicts: list[Conflict]) -> list[Conflict]:
    seen: set[tuple] = set()
    result: list[Conflict] = []
    for conflict in conflicts:
        key = (conflict.kind, conflict.message)
        if key in seen:
            continue
        seen.add(key)
        result.append(conflict)
    return result


def summarize(conflicts: list[Conflict]) -> str:
    """给日志和告警用的一句话摘要。"""
    if not conflicts:
        return "没有冲突"
    hard = sum(1 for conflict in conflicts if conflict.kind in HARD_KINDS)
    return f"{hard} 个必须处理的问题、{len(conflicts) - hard} 个提醒"
