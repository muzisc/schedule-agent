"""大模型输出的结构化契约。

为什么不直接让模型返回一段话再正则解析：
1. 解析不稳，中文口语里数字、日期写法千变万化；
2. 有了 schema 就能校验、能重试、能降级；
3. 报告里的"接口设计"一节可以直接贴这些类。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class RouterOut(BaseModel):
    """第一层：用户到底想干什么。"""

    intent: Literal["plan", "query", "chat", "replan"] = Field(
        description="plan=生成计划；query=查日程；chat=闲聊；replan=对上一版计划提意见"
    )
    reason: str = Field(default="", description="一句话说明判断依据")


class TaskDraft(BaseModel):
    """从自然语言里抽出来的一件事。"""

    title: str = Field(min_length=1, max_length=120)
    priority: int = Field(default=3, ge=1, le=5)
    estimate_min: int = Field(default=60, ge=5, le=600)
    deadline: datetime | None = None
    earliest_start: datetime | None = Field(
        default=None, description="用户指定的开始时间，例如“明天下午五点去…”"
    )
    campus: str = ""
    note: str = ""


class PlannerOut(BaseModel):
    """第二层：把用户的话拆成可排程的任务。"""

    tasks: list[TaskDraft] = Field(default_factory=list)
    reply: str = Field(default="", description="给用户看的简短确认，不要超过 60 字")


class NarratorOut(BaseModel):
    """最后：把算法算出来的计划翻译成人话。"""

    summary: str = Field(description="2-4 句话，说明怎么排的、为什么这么排")
    warnings: list[str] = Field(default_factory=list, description="需要提醒用户的地方")
    citations: list[str] = Field(default_factory=list, description="引用了哪些偏好/规则")
