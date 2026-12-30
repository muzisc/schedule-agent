"""待办任务。

关键设计：estimate_min（预计耗时）和 deadline（截止时间）是排程算法的输入；
priority 越大越重要。任务本身**不存"安排在几点"**，安排在 plan_items 里，
因为同一件事可以被重排很多次，任务本身应该保持稳定。
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import TASK_DONE, TASK_TODO
from app.core.db import Base
from app.models.base import TimestampMixin


class TaskProgress(Base):
    """按任务存储用户确认的进度和待排选择，旧任务无记录时均按初始值处理。"""

    __tablename__ = "task_progress"
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    completed_min: Mapped[int] = mapped_column(Integer, default=0)
    queued: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_limit_min: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    title: Mapped[str] = mapped_column(String(120))
    note: Mapped[str] = mapped_column(Text, default="")

    priority: Mapped[int] = mapped_column(Integer, default=3)  # 1 最低，5 最高
    estimate_min: Mapped[int] = mapped_column(Integer, default=60)  # 预计耗时（分钟）
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    earliest_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    status: Mapped[str] = mapped_column(String(20), default=TASK_TODO, index=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    campus: Mapped[str] = mapped_column(String(30), default="")  # 在哪个校区做

    # user = 用户手输；agent = 从一句话里抽取出来的
    created_by: Mapped[str] = mapped_column(String(20), default="user")
    # 长任务允许拆分，记录父任务
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )

    progress: Mapped[TaskProgress | None] = relationship(
        lazy="selectin", cascade="all, delete-orphan", uselist=False,
    )

    @property
    def completed_min(self) -> int:
        # 兼容仅记录完成状态、未累计最后一段工时的数据。
        if self.status == TASK_DONE:
            return self.estimate_min
        return self.progress.completed_min if self.progress else 0

    @property
    def remaining_min(self) -> int:
        return max(0, self.estimate_min - self.completed_min)

    def mark_done(self) -> None:
        self.ensure_progress().completed_min = self.estimate_min
        self.status = TASK_DONE

    @property
    def queued(self) -> bool:
        return bool(self.progress and self.progress.queued)

    def ensure_progress(self) -> TaskProgress:
        if self.progress is None:
            self.progress = TaskProgress(completed_min=0, queued=False)
        return self.progress
