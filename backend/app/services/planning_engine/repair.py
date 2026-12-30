"""冲突修复。

每轮先校验当前结果，再按任务编号归集有问题的条目。
保留其余安排与工时，重算通勤占用，调用 assign_all 重新分配。
指定日期、截止时间与班车窗口仍然有效，不保证所有任务都能顺延。
没有可重新分配的条目时提前结束。

按任务编号处理可以避免只移动长任务中的一段，造成重复分配。
跨校区任务调整后需要重新计算实际使用的班次，
避免已经释放的车程继续占用空档。

默认上限为 3 轮。没有硬冲突，或硬冲突数量不再减少时停止。
收尾时按冲突关联的条目索引剔除无法保留的安排，
再次校验并返回剩余未排入任务和冲突说明。
"""

from datetime import datetime, timedelta

from app.services.planning_engine.assign import assign_all
from app.services.planning_engine.slots import merge
from app.services.planning_engine.types import (
    BusyBlock,
    PlannedItem,
    PlanResult,
    Preferences,
    TaskSpec,
)
from app.services.planning_engine.validate import HARD_KINDS, validate


def _plan_blocks(items: list[PlannedItem], buffer_min: int) -> list[BusyBlock]:
    """把已排条目变成占用块，并留出缓冲。"""
    return [
        BusyBlock(
            item.start - timedelta(minutes=buffer_min),
            item.end + timedelta(minutes=buffer_min),
            item.title,
            "plan",
            item.campus,
        )
        for item in items
    ]


def _timedelta(minutes: int) -> timedelta:
    return timedelta(minutes=minutes)


def _commute_blocks(
    items: list[PlannedItem], windows: dict, buffer_min: int
) -> list[BusyBlock]:
    """根据"当前还在计划里的跨校区条目"反推它用掉的那两趟车。

    反推的依据是窗口本身：条目落在哪个窗口里，就用那个窗口的去/回程。
    这样任务挪走后，旧通勤会自动消失，不会被"幽灵车程"占着时间。
    """
    blocks: list[BusyBlock] = []
    for item in items:
        if not item.campus:
            continue
        day = item.start.date()
        # 同一个条目可能落在多个候选窗口里，选最紧的那个，
        # 这样"车次"和分配时写进理由的车次一致。
        matched = [
            window
            for window in windows.get(day, [])
            if window[4] == item.campus and window[0] <= item.start and item.end <= window[1]
        ]
        if not matched:
            continue
        window_start, window_end, out_leg, back_leg, _campus = min(
            matched, key=lambda window: window[1] - window[0]
        )
        # 整段外出时间：从发车到返程到站
        blocks.append(
            BusyBlock(
                datetime.combine(day, out_leg.depart),
                datetime.combine(day, back_leg.arrive),
                f"跨校区外出（{item.campus}）",
                "away",
                item.campus,
            )
        )
    return blocks


def validation_busy(
    base_busy: list[BusyBlock], items: list[PlannedItem], windows: dict, buffer_min: int
) -> list[BusyBlock]:
    """校验用占用：只含外部占用 + 通勤，**不含条目自己**。

    如果把条目自己的时间块也放进去，每条都会和自己重叠，
    校验就会全红——这是实现时最容易踩的坑。
    """
    return merge(base_busy + _commute_blocks(items, windows, buffer_min))


def _assign_busy(
    base_busy: list[BusyBlock], kept: list[PlannedItem], windows: dict, buffer_min: int
) -> list[BusyBlock]:
    """分配用占用：外部占用 + 保留下来的条目 + 通勤，用来给新条目找空位。"""
    return merge(
        base_busy + _plan_blocks(kept, buffer_min) + _commute_blocks(kept, windows, buffer_min)
    )


def repair(
    result: PlanResult,
    base_busy: list[BusyBlock],
    prefs: Preferences,
    tasks_by_id: dict[int, TaskSpec],
    horizon_days,
    windows: dict | None = None,
    max_rounds: int = 3,
) -> PlanResult:
    """反复"找冲突 → 拆下问题任务 → 重新分配"，直到没有硬冲突或轮数用尽。"""
    windows = windows or {}
    previous_hard = None
    rounds_used = 0

    for round_no in range(1, max_rounds + 1):
        result.items = _dedupe_items(result.items)
        busy = validation_busy(base_busy, result.items, windows, prefs.buffer_min)
        conflicts = validate(result.items, busy, prefs, tasks_by_id, result.unplaced)
        hard = [conflict for conflict in conflicts if conflict.kind in HARD_KINDS]
        if not hard:
            rounds_used = round_no - 1
            result.conflicts = conflicts
            result.rounds = rounds_used
            return result

        if previous_hard is not None and len(hard) >= previous_hard:
            rounds_used = round_no
            break
        previous_hard = len(hard)

        bad_task_ids: set[int] = set()
        for conflict in hard:
            for index in conflict.item_indexes:
                if 0 <= index < len(result.items) and result.items[index].task_id is not None:
                    bad_task_ids.add(result.items[index].task_id)
            bad_task_ids.update(tid for tid in conflict.task_ids if tid is not None)

        pending: list[TaskSpec] = []
        kept: list[PlannedItem] = []
        for item in result.items:
            if item.task_id is not None and item.task_id in bad_task_ids:
                task = tasks_by_id.get(item.task_id)
                if task is not None:
                    pending.append(task)
                    continue
            kept.append(item)

        pending = _dedupe_tasks(pending)
        if not pending:
            rounds_used = round_no
            break

        usage: dict = {}
        for item in kept:
            usage[item.start.date()] = usage.get(item.start.date(), 0) + item.minutes

        rebuilt_busy = _assign_busy(base_busy, kept, windows, prefs.buffer_min)
        new_items, still_unplaced, _ = assign_all(
            pending, rebuilt_busy, horizon_days, prefs, windows, usage
        )

        result.items = sorted(kept + new_items, key=lambda item: item.start)
        result.unplaced = _dedupe_tasks(
            [task for task in result.unplaced if task.id not in bad_task_ids] + still_unplaced
        )
        rounds_used = round_no

    # 收尾：仍有硬冲突就降级——把冲突条目挪进待排池，并写清原因
    result.items = _dedupe_items(result.items)
    busy = validation_busy(base_busy, result.items, windows, prefs.buffer_min)
    result.conflicts = validate(result.items, busy, prefs, tasks_by_id, result.unplaced)
    leftover = [c for c in result.conflicts if c.kind in HARD_KINDS]
    if leftover:
        drop_indexes: set[int] = set()
        for conflict in leftover:
            drop_indexes.update(conflict.item_indexes)
        survivors: list[PlannedItem] = []
        dropped: list[TaskSpec] = []
        for index, item in enumerate(result.items):
            if index in drop_indexes:
                task = tasks_by_id.get(item.task_id) if item.task_id else None
                if task is not None:
                    dropped.append(task)
                continue
            survivors.append(item)
        if dropped:
            result.items = survivors
            result.unplaced = _dedupe_tasks(result.unplaced + dropped)
            result.notes.append(
                f"有 {len(dropped)} 件事在 {max_rounds} 轮内排不进去，已放进待排池"
            )
        final_busy = validation_busy(base_busy, result.items, windows, prefs.buffer_min)
        result.conflicts = validate(
            result.items, final_busy, prefs, tasks_by_id, result.unplaced
        )

    result.rounds = rounds_used
    return result


def _dedupe_items(items: list[PlannedItem]) -> list[PlannedItem]:
    seen: set[tuple] = set()
    result: list[PlannedItem] = []
    for item in items:
        # 从自然语言里抽出来的草稿条目 task_id 是 None，必须带上标题，
        # 否则两件不同的新任务只要开始时间、块号相同就会被误删一条。
        key = (item.task_id, item.title, item.part, item.start)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return sorted(result, key=lambda item: item.start)


def _dedupe_tasks(tasks: list[TaskSpec]) -> list[TaskSpec]:
    seen: set[tuple[int | None, str]] = set()
    result: list[TaskSpec] = []
    for task in tasks:
        # 同理：新任务的 id 都是 None，只用 id 去重会把多件新任务合并成一件。
        key = (task.id, task.title)
        if key in seen:
            continue
        seen.add(key)
        result.append(task)
    return result
