"""把"课程 / 日程 / 作息 / 校车"变成被占用的时间块，再求出空闲区间。

这里是排程的**输入准备**部分，也是最容易出错的地方，所以每个函数都只有一个职责，
并且都能用固定输入单测。
"""

from datetime import date, datetime, time, timedelta

from app.services.planning_engine.types import (
    BusLeg,
    BusyBlock,
    CourseSpec,
    EventSpec,
    Preferences,
)
from app.services.weeks import is_active

# 碎片小于这个分钟数就不排了（再小也干不了正事）
MIN_SLICE_MIN = 25


def at(day: date, moment: time) -> datetime:
    """把"某天 + 某个时刻"合成本地 datetime。"""
    return datetime.combine(day, moment)


def day_range(start: date, days: int) -> list[date]:
    return [start + timedelta(days=offset) for offset in range(days)]


def expand_courses(
    courses: list[CourseSpec], days: list[date], semester_start: date | None = None
) -> list[BusyBlock]:
    """把每周重复的课展开成具体日期的占用块。

    `weeks` 有值且设置了学期起始日时，只展开落在教学周里的日期；
    两者缺一个就退回"每周都上"，避免因为信息不全而漏排课。
    """
    blocks: list[BusyBlock] = []
    for day in days:
        weekday = day.weekday()
        for course in courses:
            if course.weekday != weekday:
                continue
            if not is_active(course.weeks, semester_start, day):
                continue
            blocks.append(
                BusyBlock(
                    start=at(day, course.start),
                    end=at(day, course.end),
                    title=course.title,
                    kind="course",
                    campus=course.campus,
                )
            )
    return blocks


def sleep_blocks(day: date, prefs: Preferences) -> list[BusyBlock]:
    """一天里的两段睡眠：凌晨到起床、入睡到午夜。"""
    midnight = datetime.combine(day, time.min)
    next_midnight = midnight + timedelta(days=1)
    blocks: list[BusyBlock] = []
    if prefs.wake > time.min:
        blocks.append(BusyBlock(midnight, at(day, prefs.wake), "睡眠", "sleep"))
    if prefs.sleep < time(23, 59, 59):
        blocks.append(BusyBlock(at(day, prefs.sleep), next_midnight, "睡眠", "sleep"))
    return blocks


def noon_blocks(day: date, prefs: Preferences) -> list[BusyBlock]:
    """午休：开启后 12:00-14:00 不排任务，也不拆到这一段里。"""
    if not prefs.avoid_noon:
        return []
    return [BusyBlock(at(day, time(12, 0)), at(day, time(14, 0)), "午休", "break")]


def event_blocks(events: list[EventSpec], days: list[date]) -> list[BusyBlock]:
    """只保留落在规划窗口内的固定日程。"""
    window_start = datetime.combine(days[0], time.min)
    window_end = datetime.combine(days[-1], time.min) + timedelta(days=1)
    return [
        BusyBlock(event.start, event.end, event.title, "event", event.campus)
        for event in events
        if event.start < window_end and event.end > window_start
    ]


def _pick_outbound(
    legs: list[BusLeg], day: date, target: str, home: str, must_arrive_before: datetime
) -> BusLeg | None:
    """去程：取"最晚一趟还能赶上"的车。"""
    weekday = day.weekday()
    candidates = [
        leg
        for leg in legs
        if leg.from_campus == home
        and leg.to_campus == target
        and leg.runs_on(weekday)
        and at(day, leg.arrive) <= must_arrive_before
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda leg: leg.depart)


def _pick_return(
    legs: list[BusLeg], day: date, target: str, home: str, not_earlier_than: datetime
) -> BusLeg | None:
    """回程：取"办完事之后最早的一趟"。"""
    weekday = day.weekday()
    candidates = [
        leg
        for leg in legs
        if leg.from_campus == target
        and leg.to_campus == home
        and leg.runs_on(weekday)
        and at(day, leg.depart) >= not_earlier_than
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda leg: leg.depart)


def commute_for_events(
    events: list[EventSpec], legs: list[BusLeg], prefs: Preferences, days: list[date]
) -> list[BusyBlock]:
    """给"要去别的校区"的固定日程加上通勤占用。

    例如周三 15:00 在明故宫开会：必须坐上一班能赶到的校车，
    这段车程本身就是不可用的时间，不写进占用集合就会被排进任务。
    """
    blocks: list[BusyBlock] = []
    if not prefs.home_campus:
        return blocks

    for event in events:
        if event.is_travel or not prefs.requires_commute(event.campus):
            continue
        day = event.start.date()
        if day not in days:
            continue

        # 已确认去程后，抵达至开场期间仍在外校区，不能再安排本校任务。
        arrival = max((trip.end for trip in events if trip.is_travel
                       and trip.campus == event.campus and trip.end.date() == day
                       and trip.end <= event.start
                       and not any(other is not event and not other.is_travel
                                   and trip.end <= other.start < event.start
                                   for other in events)), default=None)
        if arrival is not None:
            if arrival < event.start:
                blocks.append(BusyBlock(arrival, event.start, f"到场等候：{event.title}",
                                        "commute", event.campus))
            continue

        out_leg = _pick_outbound(
            legs, day, event.campus, prefs.home_campus,
            event.start - timedelta(minutes=prefs.buffer_min),
        )
        if out_leg is not None:
            blocks.append(
                BusyBlock(
                    start=at(day, out_leg.depart),
                    end=at(day, out_leg.arrive) + timedelta(minutes=prefs.buffer_min),
                    title=f"通勤：去{event.campus}（{event.title}）",
                    kind="commute",
                    campus=event.campus,
                )
            )

        back_leg = _pick_return(
            legs, day, event.campus, prefs.home_campus,
            event.end + timedelta(minutes=prefs.buffer_min),
        )
        if back_leg is not None:
            blocks.append(
                BusyBlock(
                    start=at(day, back_leg.depart) - timedelta(minutes=prefs.buffer_min),
                    end=at(day, back_leg.arrive),
                    title=f"通勤：返回{prefs.home_campus}",
                    kind="commute",
                    campus=event.campus,
                )
            )
    return blocks


def cross_campus_windows(
    day: date,
    legs: list[BusLeg],
    home: str,
    target: str,
    buffer_min: int,
    min_minutes: int = MIN_SLICE_MIN,
) -> list[tuple[datetime, datetime, BusLeg, BusLeg, str]]:
    """异校区办事的可用时间窗：到站之后 → 返程发车之前。

    每一趟去程 × 每一趟能赶上的返程都要配对，而不是"只配最早的回程"。
    否则去程会被很紧的返程切碎，长任务反而排不进去。
    配对结果按开始时间排序，分配阶段取第一个放得下的窗口。
    """
    weekday = day.weekday()
    outbound = [
        leg for leg in legs
        if leg.from_campus == home and leg.to_campus == target and leg.runs_on(weekday)
    ]
    inbound = [
        leg for leg in legs
        if leg.from_campus == target and leg.to_campus == home and leg.runs_on(weekday)
    ]

    windows: list[tuple[datetime, datetime, BusLeg, BusLeg, str]] = []
    for out_leg in outbound:
        arrive = at(day, out_leg.arrive) + timedelta(minutes=buffer_min)
        for back_leg in inbound:
            depart = at(day, back_leg.depart) - timedelta(minutes=buffer_min)
            if depart <= arrive:
                continue
            if (depart - arrive).total_seconds() // 60 < min_minutes:
                continue
            # 带上目标校区：否则天目湖的任务可能被塞进明故宫的班车窗口
            windows.append((arrive, depart, out_leg, back_leg, target))

    windows.sort(key=lambda item: (item[0], item[1]))
    return windows


def merge(busy: list[BusyBlock]) -> list[BusyBlock]:
    """合并**真正重叠**的占用块，减少后面求差集的计算量。

    只合并 start < 上一个 end 的块，首尾相接（15:40 结束、15:40 开始）不合并：
    它们属于不同性质的时间（课上完 / 车出发），合并后标题会张冠李戴，
    排查冲突时会看到"16:25 压到了 14:00-18:35 的数据库原理"这种假冲突。
    """
    if not busy:
        return []
    ordered = sorted(busy, key=lambda block: block.start)
    merged = [
        BusyBlock(
            ordered[0].start,
            ordered[0].end,
            ordered[0].title,
            ordered[0].kind,
            ordered[0].campus,
        )
    ]
    for block in ordered[1:]:
        last = merged[-1]
        if block.start < last.end:
            merged[-1] = BusyBlock(
                last.start,
                max(last.end, block.end),
                last.title,
                last.kind,
                last.campus,
            )
        else:
            merged.append(block)
    return merged


def subtract(
    busy: list[BusyBlock], window_start: datetime, window_end: datetime
) -> list[tuple[datetime, datetime]]:
    """在 [window_start, window_end] 里挖掉占用，得到空闲区间。"""
    free: list[tuple[datetime, datetime]] = []
    cursor = window_start
    for block in merge(busy):
        if block.end <= cursor:
            continue
        if block.start >= window_end:
            break
        if block.start > cursor:
            free.append((cursor, min(block.start, window_end)))
        cursor = max(cursor, block.end)
        if cursor >= window_end:
            break
    if cursor < window_end:
        free.append((cursor, window_end))
    return [(start, end) for start, end in free if end > start]


def free_slots(
    busy: list[BusyBlock],
    days: list[date],
    prefs: Preferences,
    min_minutes: int = 0,
) -> list[tuple[datetime, datetime]]:
    """整个规划窗口内的可用区间（已扣除睡眠、课程、日程、通勤）。"""
    threshold = max(min_minutes, MIN_SLICE_MIN)
    result: list[tuple[datetime, datetime]] = []
    for day in days:
        if prefs.avoid_weekend and day.weekday() >= 5:
            continue
        day_start = at(day, prefs.wake)
        day_end = at(day, prefs.sleep)
        if day_end <= day_start:
            continue
        for start, end in subtract(busy, day_start, day_end):
            if (end - start).total_seconds() // 60 >= threshold:
                result.append((start, end))
    return result
