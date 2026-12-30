"""知识库与长期记忆。

knowledge_docs / knowledge_chunks：校历、宿舍门禁、作息说明这类"读一读"的文档，
切块后存向量，供 RAG 检索并给出来源引用。

memories：从对话和反馈里沉淀下来的"关于这个人的事实"，例如
"周三晚上要开组会""不喜欢早上 8 点前安排事情"。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import TimestampMixin


class KnowledgeDoc(TimestampMixin, Base):
    __tablename__ = "knowledge_docs"

    title: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(30), default="general")  # 校历/门禁/作息
    campus: Mapped[str] = mapped_column(String(30), default="")
    content: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(String(20), default="")


class KnowledgeChunk(TimestampMixin, Base):
    """文档切块后的最小检索单位。embedding 用 JSON 存小数数组。"""

    __tablename__ = "knowledge_chunks"

    doc_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list] = mapped_column(JSON, default=list)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class Memory(TimestampMixin, Base):
    """一条关于用户的记忆。kind: preference(偏好) / fact(事实) / rule(规划原则)。"""

    __tablename__ = "memories"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="preference")
    content: Mapped[str] = mapped_column(Text)

    # 来源：user(用户亲口说) / agent(助手推断) / feedback(从评价里学到)
    source: Mapped[str] = mapped_column(String(20), default="user")
    confidence: Mapped[int] = mapped_column(Integer, default=80)  # 0-100
    embedding: Mapped[list] = mapped_column(JSON, default=list)

    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
