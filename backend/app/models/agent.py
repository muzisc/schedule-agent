"""Agent 运行的审计记录与对话。

agent_runs 记录本次请求，agent_steps 保存可回放的步骤摘要。
实时进度通过 SSE 推给前端，历史回放读取已保存的记录。
离线模式也会执行工作流，模拟的是模型接口的输出。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import RUN_RUNNING
from app.core.db import Base
from app.models.base import TimestampMixin


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plans.id", ondelete="SET NULL"), nullable=True
    )

    goal: Mapped[str] = mapped_column(Text, default="")
    mode: Mapped[str] = mapped_column(String(10), default="live")  # live / mock
    status: Mapped[str] = mapped_column(String(20), default=RUN_RUNNING, index=True)

    started_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)

    # 成本可观测：token 用量，报告里的"性能/成本"一章要用
    token_in: Mapped[int] = mapped_column(Integer, default=0)
    token_out: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    steps: Mapped[list["AgentStep"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AgentStep.seq"
    )


class AgentStep(TimestampMixin, Base):
    """一个 Agent 节点的一次执行。args/result 存 JSON 摘要，不存完整 prompt。"""

    __tablename__ = "agent_steps"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)

    agent_name: Mapped[str] = mapped_column(String(40))  # router / planner / validator ...
    action: Mapped[str] = mapped_column(String(40), default="")  # start/finish/tool_call
    tool_name: Mapped[str] = mapped_column(String(40), default="")
    tool_args: Mapped[dict] = mapped_column(JSON, default=dict)
    tool_result: Mapped[dict] = mapped_column(JSON, default=dict)

    input_summary: Mapped[str] = mapped_column(Text, default="")
    output_summary: Mapped[str] = mapped_column(Text, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ok")
    error: Mapped[str] = mapped_column(Text, default="")

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120), default="新对话")


class Message(TimestampMixin, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))  # user / assistant / system
    content: Mapped[str] = mapped_column(Text)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
