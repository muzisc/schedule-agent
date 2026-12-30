"""提醒与用户反馈。

提醒的幂等靠 dedupe_key 唯一索引：调度器每分钟扫一次待发提醒，
即使扫了两遍、或者进程重启，同一个 key 也只会发出去一次。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import REMINDER_PENDING
from app.core.db import Base
from app.models.base import TimestampMixin


class Reminder(TimestampMixin, Base):
    __tablename__ = "reminders"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_items.id", ondelete="CASCADE"), nullable=True, index=True
    )

    fire_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    status: Mapped[str] = mapped_column(String(20), default=REMINDER_PENDING, index=True)

    title: Mapped[str] = mapped_column(String(120), default="")
    body: Mapped[str] = mapped_column(Text, default="")

    # 唯一键：防止重复发送。格式见 ReminderService.build_dedupe_key
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)

    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")


class Feedback(TimestampMixin, Base):
    """用户对某个计划的评价，是"反思重规划"的输入。"""

    __tablename__ = "feedback"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), nullable=True
    )
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )

    rating: Mapped[int] = mapped_column(Integer, default=3)  # 1-5
    tags: Mapped[str] = mapped_column(String(200), default="")  # 太满/时段不对/顺序不对
    comment: Mapped[str] = mapped_column(Text, default="")
