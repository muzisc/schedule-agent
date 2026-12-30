"""教学周解析与第几周计算。"""

from datetime import date

from app.services.weeks import (
    active_in_range,
    is_active,
    parse_weeks,
    semester_anchor,
    teaching_week,
)

SEMESTER_START = date(2026, 9, 1)  # 周二：开学的第一天


def test_parse_weeks():
    assert parse_weeks("1-16") == frozenset(range(1, 17))
    assert parse_weeks("4-8,11-17") == frozenset([*range(4, 9), *range(11, 18)])
    assert parse_weeks("课程设计1,18周") == frozenset({18})
    assert parse_weeks("") is None
    assert parse_weeks(None) is None
    assert parse_weeks("单周") is None


def test_teaching_week_aligns_to_monday():
    # 2026-09-01 是周二，教学周按那一周的周一切齐，仍然是第 1 周
    assert semester_anchor(SEMESTER_START) == date(2026, 8, 31)
    assert teaching_week(SEMESTER_START, date(2026, 8, 31)) == 1
    assert teaching_week(SEMESTER_START, date(2026, 9, 7)) == 2
    assert teaching_week(SEMESTER_START, date(2026, 11, 16)) == 12


def test_is_active():
    weeks = parse_weeks("11-12")
    assert is_active(weeks, SEMESTER_START, date(2026, 11, 9))  # 第 11 周
    assert is_active(weeks, SEMESTER_START, date(2026, 11, 16))  # 第 12 周
    assert not is_active(weeks, SEMESTER_START, date(2026, 11, 2))  # 第 10 周

    # 没填学期起始日、或周次解析不出来时，退回"每周都上"
    assert is_active(weeks, None, date(2026, 11, 2))
    assert is_active(None, SEMESTER_START, date(2026, 11, 2))


def test_active_in_range():
    weeks = parse_weeks("18")
    days = [date(2026, 11, 16), date(2026, 11, 17)]
    assert not active_in_range(weeks, SEMESTER_START, days, 0)
    # 第 18 周：2026-12-28 那一周
    late_week = [date(2026, 12, 28), date(2026, 12, 29)]
    assert active_in_range(weeks, SEMESTER_START, late_week, 1)
