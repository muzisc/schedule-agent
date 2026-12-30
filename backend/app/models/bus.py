"""校车时刻表。

为什么单独建表而不放进知识库：它要参与**排程计算**（跨校区任务必须留出
坐车时间），需要有结构化的出发/到达时间；而 RAG 向量检索只适合"读文档"，
不适合当计算输入。
"""

from datetime import time

from sqlalchemy import String, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import TimestampMixin


class BusSchedule(TimestampMixin, Base):
    __tablename__ = "bus_schedule"

    route: Mapped[str] = mapped_column(String(50))  # 例如 "校车A线 / 地铁方案"
    from_campus: Mapped[str] = mapped_column(String(30), index=True)
    to_campus: Mapped[str] = mapped_column(String(30), index=True)

    depart_at: Mapped[time] = mapped_column(Time)
    arrive_at: Mapped[time] = mapped_column(Time)

    # 星期掩码：1=周一 ... 7=周日，例如 "12345" 表示工作日。"1234567" 表示每天。
    weekday_mask: Mapped[str] = mapped_column(String(10), default="12345")
    note: Mapped[str] = mapped_column(String(200), default="")

    @property
    def duration_min(self) -> int:
        """这趟车要坐多久（分钟），跨天时按一天算。"""
        depart = self.depart_at.hour * 60 + self.depart_at.minute
        arrive = self.arrive_at.hour * 60 + self.arrive_at.minute
        if arrive < depart:  # 跨零点
            arrive += 24 * 60
        return arrive - depart
