"""排程引擎单测。

使用指定的课表、任务与时间条件验证排程，无需启动网页服务。
用例以实际时间段、冲突类型和未排入任务为断言依据。
"""

from datetime import date, datetime, time

from app.core.constants import (
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
)
from app.services.planning_service import parse_origin
from app.services.planning_engine import (
    BusLeg,
    CourseSpec,
    EngineContext,
    EventSpec,
    Preferences,
    TaskSpec,
    diff,
    generate,
    validate,
)
from app.services.planning_engine.assign import split_task
from app.services.planning_engine.engine import prepare
from app.services.planning_engine.slots import free_slots, sleep_blocks

MONDAY = date(2026, 11, 2)  # 周一

PREFS = Preferences(
    wake=time(7, 0),
    sleep=time(23, 0),
    focus_block_min=50,
    buffer_min=10,
    daily_limit_min=360,
    home_campus=CAMPUS_JIANGJUNLU,
)


def _buses() -> list[BusLeg]:
    return [
        BusLeg(CAMPUS_JIANGJUNLU, CAMPUS_MINGGUGONG, time(10, 0), time(10, 35), "12345"),
        BusLeg(CAMPUS_MINGGUGONG, CAMPUS_JIANGJUNLU, time(13, 0), time(13, 35), "12345"),
    ]


def _overlaps(item, start: datetime, end: datetime) -> bool:
    return item.start < end and item.end > start


def test_split_long_task():
    assert split_task(TaskSpec(1, "短任务", 3, 60)) == [60]
    assert split_task(TaskSpec(1, "长任务", 3, 240)) == [80, 80, 80]
    # 拆出来的块数 × 单块时长必须等于总时长
    for total in (91, 120, 200, 300):
        chunks = split_task(TaskSpec(1, "t", 3, total))
        assert sum(chunks) == total
        assert all(chunk >= 25 for chunk in chunks)


def test_task_never_overlaps_course():
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=PREFS,
        courses=[CourseSpec(0, time(8, 0), time(9, 40), "软件工程", CAMPUS_JIANGJUNLU)],
        tasks=[TaskSpec(1, "写作业", 5, 120, campus="")],
    )
    result = generate(context)

    assert result.items, "应该至少排进一块"
    course_start = datetime.combine(MONDAY, time(8, 0))
    course_end = datetime.combine(MONDAY, time(9, 40))
    for item in result.items:
        assert not _overlaps(item, course_start, course_end), f"{item.title} 压到课了"


def test_course_honors_teaching_weeks():
    # MONDAY 是 2026-11-02，第 10 周
    prefs = Preferences(semester_start=date(2026, 9, 1))

    def course_blocks(weeks):
        context = EngineContext(
            horizon_start=MONDAY,
            horizon_days=1,
            prefs=prefs,
            courses=[
                CourseSpec(
                    0,
                    time(8, 0),
                    time(9, 40),
                    "只在某些周上的课",
                    CAMPUS_JIANGJUNLU,
                    weeks,
                )
            ],
        )
        return [block for block in prepare(context).base_busy if block.kind == "course"]

    assert not course_blocks(frozenset({18}))  # 第 18 周的课，这周不该占时间
    assert course_blocks(frozenset({10}))  # 第 10 周，正常占时间
    assert course_blocks(None)  # 没写周次：按每周都上


def test_task_before_deadline():
    deadline = datetime.combine(MONDAY, time(12, 0))
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=2,
        prefs=PREFS,
        tasks=[TaskSpec(1, "赶 DDL", 5, 90, deadline=deadline)],
    )
    result = generate(context)

    assert result.items
    for item in result.items:
        assert item.end <= deadline


def test_cross_campus_task_uses_bus_window():
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=PREFS,
        buses=_buses(),
        tasks=[TaskSpec(1, "交材料", 4, 60, campus=CAMPUS_MINGGUGONG)],
    )
    result = generate(context)

    assert len(result.items) == 1
    item = result.items[0]
    assert item.campus == CAMPUS_MINGGUGONG
    assert "跨校区" in item.reason
    # 10:00 发车、10:35 到、留 10 分钟缓冲 → 最早 10:45 开始；13:00 返程前必须结束
    assert item.start >= datetime.combine(MONDAY, time(10, 45))
    assert item.end <= datetime.combine(MONDAY, time(12, 50))


def test_cross_campus_requires_bus():
    """没有校车的时候不能硬排过去，要进待排池并给出说明。"""
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=PREFS,
        buses=[],  # 没有班车
        tasks=[TaskSpec(1, "去明故宫交材料", 4, 60, campus=CAMPUS_MINGGUGONG)],
    )
    result = generate(context)

    assert all(item.campus != CAMPUS_MINGGUGONG for item in result.items)
    assert any("校车" in note for note in result.notes)


def test_overload_goes_to_unplaced_instead_of_stacking():
    """一天塞不下 20 小时的任务，结果必须是"排不进去"，而不是互相重叠。"""
    tasks = [TaskSpec(index, f"任务{index}", 3, 120) for index in range(1, 8)]
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=PREFS,
        tasks=tasks,
    )
    result = generate(context)

    assert result.unplaced, "超量时应该有任务排不进去"
    # 哪怕排不进去，也不允许出现时间重叠
    ordered = sorted(result.items, key=lambda item: item.start)
    for prev, current in zip(ordered, ordered[1:]):
        assert current.start >= prev.end
    assert result.total_minutes <= PREFS.daily_limit_min


def test_free_slots_excludes_sleep():
    busy = sleep_blocks(MONDAY, PREFS)
    slots = free_slots(busy, [MONDAY], PREFS)
    assert len(slots) == 1
    start, end = slots[0]
    assert start == datetime.combine(MONDAY, time(7, 0))
    assert end == datetime.combine(MONDAY, time(23, 0))


def test_fixed_event_blocks_time():
    event = EventSpec(
        "组会",
        datetime.combine(MONDAY, time(19, 0)),
        datetime.combine(MONDAY, time(20, 30)),
        CAMPUS_JIANGJUNLU,
    )
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=PREFS,
        events=[event],
        tasks=[TaskSpec(1, "写代码", 5, 60)],
    )
    result = generate(context)

    for item in result.items:
        assert not _overlaps(item, event.start, event.end)


def test_validate_detects_overlap_and_deadline():
    from app.services.planning_engine.types import PlannedItem

    item_a = PlannedItem(1, "A", datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 2, 10, 0))
    item_b = PlannedItem(2, "B", datetime(2026, 11, 2, 9, 30), datetime(2026, 11, 2, 10, 30))
    task_b = TaskSpec(2, "B", 3, 60, deadline=datetime(2026, 11, 2, 10, 0))

    conflicts = validate([item_a, item_b], [], PREFS, {2: task_b})
    kinds = {conflict.kind for conflict in conflicts}
    assert "overlap" in kinds
    assert "deadline_miss" in kinds


def test_diff_reports_moved_and_removed():
    from app.services.planning_engine.types import PlannedItem

    old = [
        PlannedItem(1, "写报告", datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 2, 10, 0)),
        PlannedItem(2, "复习", datetime(2026, 11, 2, 14, 0), datetime(2026, 11, 2, 15, 0)),
    ]
    new = [
        PlannedItem(1, "写报告", datetime(2026, 11, 3, 9, 0), datetime(2026, 11, 3, 10, 0)),
        PlannedItem(3, "新任务", datetime(2026, 11, 3, 11, 0), datetime(2026, 11, 3, 12, 0)),
    ]
    result = diff(old, new)

    assert len(result["moved"]) == 1
    assert result["moved"][0]["task_id"] == 1
    assert len(result["removed"]) == 1
    assert len(result["added"]) == 1


def test_diff_matches_draft_items_without_task_id():
    from app.services.planning_engine.types import PlannedItem

    # 草稿条目没有 task_id，只能按标题 + 第几块匹配；挪了时间要认成 moved
    old = [PlannedItem(None, "复习操作系统", datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 2, 10, 0))]
    new = [PlannedItem(None, "复习操作系统", datetime(2026, 11, 4, 14, 0), datetime(2026, 11, 4, 15, 0))]

    result = diff(old, new)
    assert len(result["moved"]) == 1
    assert result["added"] == []
    assert result["removed"] == []


def test_dedupe_keeps_distinct_new_tasks():
    """新任务的 id 都是 None，去重不能只按 id，否则多件新任务会合并成一条。"""
    from app.services.planning_engine.repair import _dedupe_tasks

    tasks = [TaskSpec(None, "A"), TaskSpec(None, "B"), TaskSpec(None, "A")]
    assert [task.title for task in _dedupe_tasks(tasks)] == ["A", "B"]


def test_relax_preferences_reads_daily_hours():
    from app.agents.nodes import _relax_preferences

    updated = _relax_preferences(PREFS, "太满了，每天最多两小时")
    assert updated.daily_limit_min == 120


def test_avoid_noon_keeps_lunch_free():
    prefs = Preferences(
        wake=time(7, 0),
        sleep=time(23, 0),
        focus_block_min=50,
        buffer_min=10,
        daily_limit_min=600,
        avoid_noon=True,
    )
    context = EngineContext(
        horizon_start=MONDAY,
        horizon_days=1,
        prefs=prefs,
        tasks=[TaskSpec(1, "写作业", 5, 240)],
    )
    result = generate(context)

    lunch_start = datetime.combine(MONDAY, time(12, 0))
    lunch_end = datetime.combine(MONDAY, time(14, 0))
    for item in result.items:
        assert not (item.start < lunch_end and item.end > lunch_start), f"{item.title} 排进了午休"


def test_parse_origin_reads_explicit_start_campus():
    assert parse_origin("从将军路出发去天目湖") == CAMPUS_JIANGJUNLU
    assert parse_origin("我从明故宫校区去天目湖") == CAMPUS_MINGGUGONG
    assert parse_origin("周五下午去天目湖") is None
    assert parse_origin("从将军路东区上车") == CAMPUS_JIANGJUNLU
    assert parse_origin("去天目湖") is None
