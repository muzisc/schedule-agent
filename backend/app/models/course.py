"""课程表与固定日程。

课程是"每周重复"的，所以用 weekday + 起止时间 + 生效周次描述；
固定日程是"某一天某一段时间"的绝对时间。两者合起来构成排程的硬约束。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import TimestampMixin


class Course(TimestampMixin, Base):
    """一门课。weekday 用 0=周一 ... 6=周日，和 Python 的 date.weekday() 一致。"""

    __tablename__ = "courses"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    teacher: Mapped[str] = mapped_column(String(50), default="")
    location: Mapped[str] = mapped_column(String(100), default="")
    campus: Mapped[str] = mapped_column(String(30), default="")

    weekday: Mapped[int] = mapped_column(Integer)  # 0 周一
    start_time: Mapped[Time] = mapped_column(Time)
    end_time: Mapped[Time] = mapped_column(Time)

    # 生效周次，例如 "1-16"；week_type 处理单双周
    weeks: Mapped[str] = mapped_column(String(50), default="1-16")
    week_type: Mapped[str] = mapped_column(String(10), default="all")  # all/odd/even

    color: Mapped[str] = mapped_column(String(20), default="#409eff")


class CalendarEvent(TimestampMixin, Base):
    """一次性安排：会议、考试、回家、去医院…… is_fixed=True 表示不可移动。"""

    __tablename__ = "calendar_events"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    location: Mapped[str] = mapped_column(String(100), default="")
    campus: Mapped[str] = mapped_column(String(30), default="")
    type: Mapped[str] = mapped_column(String(20), default="event")  # event/exam/travel
    is_fixed: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(500), default="")
