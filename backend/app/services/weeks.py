"""教学周工具：解析课表里的周次，并按学期起始日算出"第几周"。

课表的 `weeks` 字段是给人看的（如 "1-16"、"4-8,11-17"），这里把它变成数字集合，
再判断某一天是否落在这些周里。解析不出来时返回 None，表示"按每周都上处理"，
这样旧数据、手填的奇怪格式都不会把课直接弄丢。
"""

from __future__ import annotations

import re
from datetime import date, timedelta

_WEEK_RANGE_RE = re.compile(r"^(\d{1,2})\s*[-—~]\s*(\d{1,2})$")


def parse_weeks(text: str | None) -> frozenset[int] | None:
    """'1-16' → {1..16}；'4-8,11-17' → {4..8, 11..17}；解析不出返回 None。"""
    raw = (text or "").replace("周", "").strip()
    if not raw:
        return None

    numbers: set[int] = set()
    for part in re.split(r"[,，、]", raw):
        part = part.strip()
        match = _WEEK_RANGE_RE.match(part)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if start <= end:
                numbers.update(range(start, end + 1))
        elif part.isdigit():
            numbers.add(int(part))
    return frozenset(numbers) if numbers else None


def semester_anchor(semester_start: date) -> date:
    """把"第一周第一天"对齐到那一周的周一。

    学校通常按周一至周日划分教学周；即使第一周从周二开始上课，
    这一周也仍然算第 1 周。用户填周几都不影响。
    """
    return semester_start - timedelta(days=semester_start.weekday())


def teaching_week(semester_start: date, day: date) -> int:
    """day 是第几教学周；学期开始前会返回 0 或负数。"""
    return (day - semester_anchor(semester_start)).days // 7 + 1


def is_active(weeks: frozenset[int] | None, semester_start: date | None, day: date) -> bool:
    """这门课在 day 这天上不上。没有学期起始日、或周次解析不出来时按"上"处理。"""
    if weeks is None or semester_start is None:
        return True
    return teaching_week(semester_start, day) in weeks


def active_in_range(
    weeks: frozenset[int] | None,
    semester_start: date | None,
    days: list[date],
    weekday: int,
) -> bool:
    """给定日期范围，这门课是否至少有一次落在有效教学周里。"""
    return any(
        day.weekday() == weekday and is_active(weeks, semester_start, day) for day in days
    )
