"""首页看板：把"今天要干什么、下一班车几点、还有多少任务"一次查出来。

做成一个接口而不是让前端调五个接口，是因为首页要一次画完，
减少请求数在演示时更稳（少一次失败机会）。
"""

from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.constants import (
    CAMPUS_JIANGJUNLU,
    TASK_CANCELLED,
    TASK_DONE,
    TASK_TODO,
    WEEKDAY_NAMES,
)
from app.core.db import get_db
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.task import Task
from app.models.user import User, UserPreference
from app.services.task_recovery import unfinished
from app.services.weeks import is_active, parse_weeks

router = APIRouter(prefix="/dashboard", tags=["看板"])


def _minutes_between(start: time, end: time) -> int:
    """同一时间段长度（分钟）。"""
    s = start.hour * 60 + start.minute
    e = end.hour * 60 + end.minute
    return max(0, e - s)


def _next_bus(db: Session, now: datetime) -> tuple[BusSchedule | None, str]:
    """找下一班校车。

    往后最多找 7 天：今天没班次就看明天，明天还没有就继续往后（周末没车）。
    标签会显示"今天 / 明天 / 周一"，这样任何时候打开首页都有内容。
    """

    def query(weekday_index: int, after: time):
        return db.scalars(
            select(BusSchedule)
            .where(
                BusSchedule.weekday_mask.contains(str(weekday_index + 1)),
                BusSchedule.depart_at >= after,
                BusSchedule.from_campus == CAMPUS_JIANGJUNLU,
            )
            .order_by(BusSchedule.depart_at)
            .limit(1)
        ).first()

    for offset in range(8):
        day = now + timedelta(days=offset)
        after = now.time() if offset == 0 else time.min
        bus = query(day.weekday(), after)
        if bus is None:
            continue
        if offset == 0:
            label = "今天"
        elif offset == 1:
            label = "明天"
        else:
            label = WEEKDAY_NAMES[day.weekday()]
        return bus, label

    return None, ""


@router.get("", summary="首页数据")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now()
    today = now.date()
    weekday = today.weekday()  # 0=周一

    # 一次取回全部课程：今天要展示的、以及本周负荷条都要用
    all_courses = db.scalars(
        select(Course).where(Course.user_id == user.id).order_by(Course.start_time)
    ).all()
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    semester_start = pref.semester_start if pref is not None else None
    course_weeks = [(course, parse_weeks(course.weeks)) for course in all_courses]
    today_courses = [
        course
        for course, weeks in course_weeks
        if course.weekday == weekday and is_active(weeks, semester_start, today)
    ]

    # 今天剩余的固定日程
    day_start = datetime.combine(today, time.min)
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

    # 待办里最紧急的 5 条：已逾期的单独在“已逾期”里看，不混进待办
    todo_tasks = db.scalars(
        select(Task)
        .where(
            Task.user_id == user.id,
            Task.status == TASK_TODO,
            or_(Task.deadline.is_(None), Task.deadline >= now),
        )
        .order_by(Task.deadline.is_(None), Task.deadline, Task.priority.desc())
        .limit(5)
    ).all()

    counts = dict(
        db.execute(
            select(Task.status, func.count()).where(Task.user_id == user.id).group_by(Task.status)
        ).all()
    )
    done = counts.get(TASK_DONE, 0)
    cancelled = counts.get(TASK_CANCELLED, 0)
    total = sum(counts.values())
    overdue = db.scalar(
        select(func.count()).where(
            Task.user_id == user.id,
            Task.status.notin_([TASK_DONE, TASK_CANCELLED]),
            Task.deadline.is_not(None),
            Task.deadline < now,
        )
    )

    # 下一班校车：默认看"从常在校区（将军路）出发"的班次
    next_bus, next_bus_day = _next_bus(db, now)

    # 本周（周一到周日）每天的上课时长，前端画负荷条
    week_start = today - timedelta(days=today.weekday())
    week_load = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        week_load.append(
            {
                "date": day.isoformat(),
                "weekday": day.strftime("%m-%d"),
                "course_min": sum(
                    _minutes_between(course.start_time, course.end_time)
                    for course, weeks in course_weeks
                    if course.weekday == day.weekday() and is_active(weeks, semester_start, day)
                ),
            }
        )

    return ok(
        {
            "today": today.isoformat(),
            "unfinished": unfinished(db, user, now),
            "courses": [
                {
                    "id": c.id,
                    "name": c.name,
                    "location": c.location,
                    "campus": c.campus,
                    "start_time": c.start_time.strftime("%H:%M"),
                    "end_time": c.end_time.strftime("%H:%M"),
                    "color": c.color,
                }
                for c in today_courses
            ],
            "events": [
                {
                    "id": e.id,
                    "title": e.title,
                    "start_at": e.start_at.isoformat(timespec="minutes"),
                    "end_at": e.end_at.isoformat(timespec="minutes"),
                    "campus": e.campus,
                }
                for e in events
            ],
            "todo_tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "priority": t.priority,
                    "estimate_min": t.estimate_min,
                    "deadline": t.deadline.isoformat(timespec="minutes") if t.deadline else None,
                }
                for t in todo_tasks
            ],
            "stats": {
                "total": total,
                "done": done,
                "overdue": overdue or 0,
                "pending": total - done - cancelled - (overdue or 0),
            },
            "next_bus": None
            if next_bus is None
            else {
                "day": next_bus_day,
                "route": next_bus.route,
                "from_campus": next_bus.from_campus,
                "to_campus": next_bus.to_campus,
                "depart_at": next_bus.depart_at.strftime("%H:%M"),
                "arrive_at": next_bus.arrive_at.strftime("%H:%M"),
                "duration_min": next_bus.duration_min,
            },
            "week_load": week_load,
        }
    )
