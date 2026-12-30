"""用户与用户偏好。

偏好表单独放，是因为：① 它几乎不会随用户表一起查；② 以后加字段（比如作息、
缓冲策略）不用动用户表。
"""

from datetime import date, time

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class User(TimestampMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    nickname: Mapped[str] = mapped_column(String(50), default="")

    preferences: Mapped["UserPreference | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class UserPreference(TimestampMixin, Base):
    """排程算法要用的个人参数。都有默认值，新用户不填也能算。"""

    __tablename__ = "user_preferences"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )

    # 作息边界：这两个时间点之间不排任务
    wake_time: Mapped[time] = mapped_column(Time, default=lambda: time(7, 30))
    sleep_time: Mapped[time] = mapped_column(Time, default=lambda: time(23, 30))

    # 单块专注最短时长（分钟）：低于它的碎片不排
    focus_block_min: Mapped[int] = mapped_column(Integer, default=50)
    # 两个安排之间的缓冲（分钟），比如走路、喘息
    buffer_min: Mapped[int] = mapped_column(Integer, default=10)
    # 单日总任务上限（分钟），防止把一天排满
    daily_limit_min: Mapped[int] = mapped_column(Integer, default=360)
    avoid_weekend: Mapped[bool] = mapped_column(Boolean, default=False)

    # 预留的任意扩展，避免以后为了一个字段改表
    extra: Mapped[dict] = mapped_column(JSON, default=dict)

    @property
    def semester_start(self) -> date | None:
        """学期第一周第一天，存在 extra 里，不额外加列。"""
        raw = (self.extra or {}).get("semester_start")
        if not raw:
            return None
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            return None

    @property
    def avoid_noon(self) -> bool:
        """中午 12:00-14:00 是否留出来午休。"""
        return bool((self.extra or {}).get("avoid_noon"))

    user: Mapped[User] = relationship(back_populates="preferences")
