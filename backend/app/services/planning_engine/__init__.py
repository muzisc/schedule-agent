"""排程引擎对外接口。

外部只用 `from app.services.planning_engine import ...` 这些名字。
内部四个文件各管一段：slots（算空档）→ assign（塞任务）→ validate（找冲突）→ repair（修）。
"""

from app.services.planning_engine.engine import (
    EngineContext,
    Prepared,
    assign,
    check,
    diff,
    fix,
    generate,
    metrics,
    prepare,
)
from app.services.planning_engine.slots import day_range, free_slots
from app.services.planning_engine.types import (
    BusLeg,
    BusyBlock,
    Conflict,
    CourseSpec,
    EventSpec,
    PlannedItem,
    PlanResult,
    Preferences,
    TaskSpec,
)
from app.services.planning_engine.validate import summarize, validate

__all__ = [
    "BusLeg",
    "BusyBlock",
    "Conflict",
    "CourseSpec",
    "EngineContext",
    "EventSpec",
    "PlanResult",
    "PlannedItem",
    "Preferences",
    "Prepared",
    "TaskSpec",
    "assign",
    "check",
    "day_range",
    "diff",
    "fix",
    "free_slots",
    "generate",
    "metrics",
    "prepare",
    "summarize",
    "validate",
]
