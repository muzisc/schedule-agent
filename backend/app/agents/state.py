"""Agent 运行的依赖与状态。

把"节点需要的外部依赖"（数据库、用户、模型、事件回调）收进 RunDeps，
节点函数就只依赖 `(deps, state)` 两个参数，好读也好测。
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict

from sqlalchemy.orm import Session

from app.agents.llm.base import LLMProvider
from app.models.user import User


class PlanState(TypedDict, total=False):
    """图的状态。LangGraph 每经过一个节点就合并一次返回值。"""

    goal: str
    intent: str
    parent_plan_id: int | None
    new_specs: Any  # list[TaskSpec]：从自然语言里抽出来的新任务
    answer_payload: dict  # 查询、追问或受阻等情况的直接回答
    keep_active: bool
    snapshot: str
    context: Any  # EngineContext
    prepared: Any  # Prepared
    result: Any  # PlanResult
    has_hard: bool
    explanation: str
    warnings: list[str]
    soft_warnings: list[str]
    cancelled_task_ids: list[int]
    cancelled_titles: list[str]
    cancelled_event: dict
    freed_slot: dict
    replacement: bool
    citations: list[str]
    plan_id: int
    notes: list[str]


@dataclass
class RunDeps:
    """一次运行共享的依赖。"""

    db: Session
    user: User
    provider: LLMProvider
    emit: Callable[[str, dict], None]
    recorder: Any  # StepRecorder
    horizon_days: int
    run_id: int | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
