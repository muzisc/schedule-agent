"""系统类接口：健康检查与前端要用的枚举常量。

/meta 是给前端下拉框用的：校区、任务状态、计划状态都从后端取，
避免前后端各写一份中文常量，改的时候漏改一边。
"""

from fastapi import APIRouter

from app.core.constants import (
    CAMPUSES,
    PLAN_STATUSES,
    TASK_STATUSES,
    WEEKDAY_NAMES,
)
from app.core.responses import ok

router = APIRouter(tags=["系统"])


@router.get("/health", summary="健康检查")
def health():
    return ok({"status": "up"})


@router.get("/meta", summary="前端需要的枚举常量")
def meta():
    return ok(
        {
            "campuses": CAMPUSES,
            "task_statuses": TASK_STATUSES,
            "plan_statuses": PLAN_STATUSES,
            "weekday_names": WEEKDAY_NAMES,
        }
    )
