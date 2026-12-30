"""计划与计划条目。

生成草稿时写入 Plan 和对应的 PlanItem。查询或追问可以直接返回回答。
普通计划采用后为 active，固定日程确认后为 confirmed，并追加日历事件。

用户反馈重排会生成关联上一版的草稿。
通过版本号与 parent_plan_id 可以追踪前后两版安排的变化。
"""

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import PLAN_DRAFT
from app.core.db import Base
from app.models.base import TimestampMixin


class Plan(TimestampMixin, Base):
    __tablename__ = "plans"
    __table_args__ = (UniqueConstraint("user_id", "version", name="uq_plan_user_version"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    horizon_start: Mapped[date] = mapped_column(Date)
    horizon_end: Mapped[date] = mapped_column(Date)

    status: Mapped[str] = mapped_column(String(20), default=PLAN_DRAFT, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    parent_plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plans.id", ondelete="SET NULL"), nullable=True
    )

    # 生成计划时用户的原话，便于回放和追责
    goal: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    # 质量指标：总时长、未排入数量、冲突数、修复轮数等
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)

    items: Mapped[list["PlanItem"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanItem.start_at"
    )


class PlanItem(TimestampMixin, Base):
    """计划中的一条安排。task_id 为空表示这是固定日程占位，不是任务。"""

    __tablename__ = "plan_items"

    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )

    title: Mapped[str] = mapped_column(String(120))
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    campus: Mapped[str] = mapped_column(String(30), default="")

    # 用户手动钉住的时间，重排时不要动它
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # 为什么排在这里（给用户看的一句话）
    reason: Mapped[str] = mapped_column(String(200), default="")

    plan: Mapped[Plan] = relationship(back_populates="items")

    @property
    def minutes(self) -> int:
        """这一条占多长时间（分钟）。采用计划时用它给新任务估时。"""
        return int((self.end_at - self.start_at).total_seconds() // 60)
