"""简单问答：课程、班车、日程和知识库。

这里刻意不调用大模型：问题都能用结构化数据精确回答，
用代码查库比让模型"回忆"时刻表可靠得多。
"""

import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import (
    CAMPUS_INNOVATION,
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
    CAMPUS_TIANMUHU,
    HOME_CAMPUS,
)
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.user import User, UserPreference
from app.services import knowledge_service, planning_service
from app.services.weeks import is_active, parse_weeks, teaching_week
from seeds.bus_timetable import TRANSIT_MORE_URL

BUS_CITATIONS = ["校车时刻表（2026-11-02 起）", TRANSIT_MORE_URL]

DAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
DAY_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
CAMPUS_ALIASES = {
    "将军路": CAMPUS_JIANGJUNLU,
    "明故宫": CAMPUS_MINGGUGONG,
    "天目湖": CAMPUS_TIANMUHU,
    "创新港": CAMPUS_INNOVATION,
}
CAMPUS_RE = "将军路|明故宫|天目湖|创新港"
PERIODS = [
    ("早上", 0, 9 * 60),
    ("上午", 0, 12 * 60),
    ("中午", 11 * 60, 14 * 60),
    ("下午", 12 * 60, 18 * 60),
    ("晚上", 17 * 60, 24 * 60),
]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _campus(token: str) -> str:
    return CAMPUS_ALIASES[token]


def _pick_day(question: str, today: date) -> date:
    if "大后天" in question:
        return today + timedelta(days=3)
    if "后天" in question:
        return today + timedelta(days=2)
    if "明天" in question or "明日" in question:
        return today + timedelta(days=1)
    if "周末" in question:
        if today.weekday() >= 5:
            return today
        return today + timedelta(days=5 - today.weekday())
    if "今天" in question or "今日" in question or "今晚" in question:
        return today

    match = re.search(r"(下周|这周|本周)?(?:周|星期|礼拜)([一二三四五六日天])", question)
    if match:
        target = DAY_INDEX[match.group(2)]
        if match.group(1) == "下周":
            days = 7 - today.weekday() + target
        elif match.group(1) in ("这周", "本周"):
            days = target - today.weekday()
        else:
            days = (target - today.weekday()) % 7
        return today + timedelta(days=days)
    return today


def _day_label(day: date, today: date) -> str:
    if day == today:
        return "今天"
    if day == today + timedelta(days=1):
        return "明天"
    if day == today + timedelta(days=2):
        return "后天"
    return f"{day.month} 月 {day.day} 日 {DAY_NAMES[day.weekday()]}"


def _period(question: str) -> tuple[str, int, int]:
    if "今晚" in question:
        return "晚上", 17 * 60, 24 * 60
    if "早八" in question:
        return "早上", 7 * 60, 9 * 60
    for label, start, end in PERIODS:
        if label in question:
            return label, start, end
    if "晚课" in question:
        return "晚上", 17 * 60, 24 * 60
    return "", 0, 24 * 60


def _pref(db: Session, user: User) -> UserPreference | None:
    return db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))


def _course_rows(db: Session, user: User, day: date) -> list[Course]:
    pref = _pref(db, user)
    semester_start = pref.semester_start if pref is not None else None
    rows = db.scalars(
        select(Course)
        .where(Course.user_id == user.id, Course.weekday == day.weekday())
        .order_by(Course.start_time)
    ).all()
    return [
        course
        for course in rows
        if is_active(parse_weeks(course.weeks), semester_start, day)
    ]


def _in_period(start: int, end: int, period_start: int, period_end: int) -> bool:
    return start < period_end and end > period_start


def _answer_courses(
    db: Session, user: User, day: date, now: datetime, question: str
) -> dict:
    period_word, period_start, period_end = _period(question)
    label = _day_label(day, now.date())
    title = f"{label}{period_word}"

    day_courses = _course_rows(db, user, day)
    if not day_courses:
        return _course_payload(f"{title}没有课。", [], day)

    courses = [
        course
        for course in day_courses
        if _in_period(
            _minutes(course.start_time),
            _minutes(course.end_time),
            period_start,
            period_end,
        )
    ]
    if not courses:
        return _course_payload(f"{title}没有课。", [], day)

    if "下课" in question:
        last = max(courses, key=lambda course: course.end_time)
        answer = f"{title}最晚 {last.end_time:%H:%M} 下课（{last.name}）。"
        return _course_payload(answer, [], day)

    if ("第一" in question or "第1" in question) and "课" in question:
        first = min(courses, key=lambda course: course.start_time)
        answer = f"{title}第一门课是 {first.start_time:%H:%M} 的「{first.name}」。"
        return _course_payload(answer, [], day)

    remaining_only = any(
        word in question for word in ("还有", "剩下", "没上", "接下来", "之后")
    )
    if day == now.date() and remaining_only:
        courses = [
            course
            for course in courses
            if datetime.combine(day, course.end_time) > now
        ]

    if not courses:
        return _course_payload(f"{title}的课已经上完了。", [], day)

    prefix = "还有" if remaining_only else "有"
    lines = [f"{title}{prefix} {len(courses)} 门课："]
    items = []
    for course in courses:
        location = f"（{course.location}）" if course.location else ""
        lines.append(
            f"{course.start_time:%H:%M}-{course.end_time:%H:%M} {course.name}{location}"
        )
        items.append(
            {
                "kind": "course",
                "title": course.name,
                "start": course.start_time.strftime("%H:%M"),
                "end": course.end_time.strftime("%H:%M"),
                "location": course.location,
                "campus": course.campus,
                "weeks": course.weeks,
            }
        )

    pref = _pref(db, user)
    semester_start = pref.semester_start if pref is not None else None
    citations = ["课程表"]
    if semester_start is not None and day >= semester_start:
        citations.append(f"第 {teaching_week(semester_start, day)} 教学周")
    return _course_payload("\n".join(lines), items, day, citations)


def _course_payload(
    answer: str, items: list[dict], day: date, citations: list[str] | None = None
) -> dict:
    return {
        "kind": "courses",
        "answer": answer,
        "items": items,
        "citations": citations or ["课程表"],
        "date": day.isoformat(),
    }


def _answer_schedule(
    db: Session, user: User, day: date, now: datetime
) -> dict:
    label = _day_label(day, now.date())
    entries: list[tuple[datetime, str]] = []
    items: list[dict] = []

    for course in _course_rows(db, user, day):
        start = datetime.combine(day, course.start_time)
        end = datetime.combine(day, course.end_time)
        if day == now.date() and end <= now:
            continue
        entries.append((start, f"{start:%H:%M}-{end:%H:%M} {course.name}"))
        items.append(
            {
                "kind": "course",
                "title": course.name,
                "start": start.strftime("%H:%M"),
                "end": end.strftime("%H:%M"),
                "location": course.location,
            }
        )

    day_start = datetime.combine(day, time.min)
    day_end = day_start + timedelta(days=1)
    events = db.scalars(
        select(CalendarEvent)
        .where(
            CalendarEvent.user_id == user.id,
            CalendarEvent.end_at > day_start,
            CalendarEvent.start_at < day_end,
        )
        .order_by(CalendarEvent.start_at)
    ).all()
    for event in events:
        if day == now.date() and event.end_at <= now:
            continue
        entries.append(
            (event.start_at, f"{event.start_at:%H:%M}-{event.end_at:%H:%M} {event.title}")
        )
        items.append(
            {
                "kind": "event",
                "title": event.title,
                "start": event.start_at.strftime("%H:%M"),
                "end": event.end_at.strftime("%H:%M"),
                "location": event.location,
            }
        )

    has_plan = False
    for plan_item in planning_service.week_items(db, user, day_start, day_end):
        start = datetime.fromisoformat(plan_item["start"])
        end = datetime.fromisoformat(plan_item["end"])
        if day == now.date() and end <= now:
            continue
        has_plan = True
        entries.append((start, f"{start:%H:%M}-{end:%H:%M} {plan_item['title']}（计划）"))
        items.append(
            {
                "kind": "plan",
                "title": plan_item["title"],
                "start": start.strftime("%H:%M"),
                "end": end.strftime("%H:%M"),
                "campus": plan_item["campus"],
            }
        )

    entries.sort(key=lambda entry: entry[0])
    if not entries:
        answer = f"{label}接下来没有安排了。"
    else:
        lines = [f"{label}接下来有 {len(entries)} 项安排："]
        lines.extend(text for _, text in entries)
        answer = "\n".join(lines)

    citations = ["课程表", "日程"]
    if has_plan:
        citations.append("生效计划")
    return {
        "kind": "schedule",
        "answer": answer,
        "items": items,
        "citations": citations,
        "date": day.isoformat(),
    }


def _bus_direction(question: str, home_campus: str = HOME_CAMPUS) -> tuple[str, str | None]:
    origin = home_campus
    target = None

    match = re.search(
        rf"(?:从)?({CAMPUS_RE})(?:校区)?(?:到|去|开往|→)({CAMPUS_RE})",
        question,
    )
    if match:
        return _campus(match.group(1)), _campus(match.group(2))

    from_match = re.search(rf"从({CAMPUS_RE})", question) or re.search(
        rf"({CAMPUS_RE})(?:校区)?出发", question
    )
    if from_match:
        origin = _campus(from_match.group(1))

    to_match = re.search(rf"(?:去|到|开往|回)({CAMPUS_RE})", question)
    if to_match:
        target = _campus(to_match.group(1))

    if not from_match and target is None:
        mentions = {_campus(token) for token in re.findall(CAMPUS_RE, question)}
        if len(mentions) == 1:
            origin = mentions.pop()

    if target == origin:
        target = None
    return origin, target


def _bus_rows(
    db: Session, day: date, origin: str, target: str | None
) -> list[BusSchedule]:
    mask = str(day.weekday() + 1)
    stmt = (
        select(BusSchedule)
        .where(
            BusSchedule.weekday_mask.contains(mask),
            BusSchedule.from_campus == origin,
        )
        .order_by(BusSchedule.depart_at)
    )
    if target is not None:
        stmt = stmt.where(BusSchedule.to_campus == target)
    return list(db.scalars(stmt).all())


def _answer_buses(
    db: Session, day: date, now: datetime, question: str, home_campus: str = HOME_CAMPUS
) -> dict:
    origin, target = _bus_direction(question, home_campus)
    period_word, period_start, period_end = _period(question)
    rows = [
        row
        for row in _bus_rows(db, day, origin, target)
        if _in_period(
            _minutes(row.depart_at),
            _minutes(row.arrive_at) if row.arrive_at > row.depart_at else 24 * 60,
            period_start,
            period_end,
        )
    ]

    next_only = any(word in question for word in ("下一班", "最近", "接下来"))
    remaining_only = next_only or any(
        word in question for word in ("还有", "剩下", "之后")
    )
    expired = False
    if day == now.date():
        now_min = now.hour * 60 + now.minute
        if period_word and period_end <= now_min:
            rows = []
            expired = True
        else:
            rows = [row for row in rows if row.depart_at >= now.time()]
            remaining_only = True

    label = _day_label(day, now.date())
    direction = f"从{origin}出发"
    if target is not None:
        direction += f"去{target}"

    if not rows:
        if expired:
            answer = f"{label}{period_word}{direction}的班车已经过了。"
        elif day == now.date() and remaining_only:
            answer = f"{label}{period_word}{direction}的班车已经没有了。"
        else:
            answer = f"{label}{period_word}{direction}没有班车。"
        return {
            "kind": "buses",
            "answer": answer,
            "items": [],
            "citations": BUS_CITATIONS,
            "date": day.isoformat(),
        }

    if next_only:
        bus = rows[0]
        answer = (
            f"下一班是 {bus.depart_at:%H:%M} 从{bus.from_campus}出发，"
            f"开往{bus.to_campus}，{bus.arrive_at:%H:%M} 到，约 {bus.duration_min} 分钟。"
        )
        items = [_bus_item(bus)]
    else:
        prefix = "还有" if remaining_only else "有"
        lines = [f"{label}{period_word}{direction}{prefix} {len(rows)} 班校车："]
        lines.extend(
            f"{bus.depart_at:%H:%M} → {bus.to_campus}（{bus.arrive_at:%H:%M} 到）"
            for bus in rows
        )
        answer = "\n".join(lines)
        items = [_bus_item(bus) for bus in rows]

    return {
        "kind": "buses",
        "answer": answer,
        "items": items,
        "citations": BUS_CITATIONS,
        "date": day.isoformat(),
    }


def _bus_item(bus: BusSchedule) -> dict:
    return {
        "kind": "bus",
        "depart": bus.depart_at.strftime("%H:%M"),
        "arrive": bus.arrive_at.strftime("%H:%M"),
        "from": bus.from_campus,
        "to": bus.to_campus,
        "route": bus.route,
        "duration_min": bus.duration_min,
    }


def answer(
    db: Session,
    user: User,
    question: str,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now()
    today = now.date()
    text = question.strip()
    day = _pick_day(text, today)

    if any(word in text for word in ("课", "上课", "课程", "几节", "早八")):
        return _answer_courses(db, user, day, now, text)

    if any(
        word in text
        for word in (
            "门禁",
            "图书馆",
            "校历",
            "通勤",
            "怎么坐",
            "怎么走",
            "在哪坐",
            "几点关门",
            "票价",
            "多少钱",
            "乘车点",
            "放假",
        )
    ):
        snippets = knowledge_service.search(db, text, top_k=2)
        if snippets:
            if any(word in text for word in ("校车", "班车", "通勤", "乘车")):
                transit = [item for item in snippets if item.get("category") == "通勤"]
                if transit:
                    snippets = transit
            elif any(word in text for word in ("门禁", "作息")):
                dorm = [item for item in snippets if item.get("category") == "作息"]
                if dorm:
                    snippets = dorm
            lines = ["我查到这些说明："]
            lines.extend(f"- {item['text']}（{item['source']}）" for item in snippets)
            return {
                "kind": "knowledge",
                "answer": "\n".join(lines),
                "items": [],
                "citations": [item["source"] for item in snippets],
                "date": day.isoformat(),
            }

    if any(
        word in text
        for word in ("班车", "校车", "大巴", "发车", "几班", "下一班", "车")
    ):
        home_campus = planning_service.infer_home_campus(db, user)
        return _answer_buses(db, day, now, text, home_campus=home_campus)

    if any(
        word in text for word in ("安排", "日程", "计划", "什么事", "还有什么", "考试", "会议", "开会", "面试", "答辩")
    ):
        return _answer_schedule(db, user, day, now)

    if any(word in text for word in ("你好", "在吗", "hello", "hi")):
        return {
            "kind": "chat",
            "answer": "你好，我可以回答今天/明天的课程、班车和安排，比如“今天还有哪些课”“下一班校车”。",
            "items": [],
            "citations": [],
            "date": day.isoformat(),
        }

    return {
        "kind": "unknown",
        "answer": (
            "这个问题我还不会。你可以问我：今天还有哪些课、今天还有哪些班车、"
            "下一班校车、今天还有什么安排。"
        ),
        "items": [],
        "citations": [],
        "date": day.isoformat(),
    }
