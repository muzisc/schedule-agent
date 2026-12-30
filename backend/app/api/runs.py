"""Agent 运行记录：列表、详情、回放。

调试与演示时最有用的一屏：把某次运行的每一步（谁、调了什么、多久、结论）重新放一遍，
即使当时没录屏也能讲清楚"多 Agent 到底在干什么"。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.agent import AgentRun
from app.models.user import User

router = APIRouter(prefix="/runs", tags=["Agent 运行"])


@router.get("", summary="最近的运行")
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(AgentRun)
        .options(selectinload(AgentRun.steps))  # 避免每条 run 再查一次 steps（N+1）
        .where(AgentRun.user_id == user.id)
        .order_by(AgentRun.id.desc())
        .limit(limit)
    ).all()
    return ok(
        [
            {
                "id": run.id,
                "goal": run.goal,
                "mode": run.mode,
                "status": run.status,
                "plan_id": run.plan_id,
                "latency_ms": run.latency_ms,
                "tokens": {"in": run.token_in, "out": run.token_out},
                "started_at": run.started_at.isoformat(timespec="seconds"),
                "steps": len(run.steps),
                "error": run.error,
            }
            for run in rows
        ]
    )


@router.get("/{run_id}", summary="运行详情（含每一步）")
def run_detail(
    run_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.get(AgentRun, run_id)
    if run is None or run.user_id != user.id:
        raise AppError("运行记录不存在", code=1409, http_status=404)

    return ok(
        {
            "id": run.id,
            "goal": run.goal,
            "mode": run.mode,
            "status": run.status,
            "plan_id": run.plan_id,
            "latency_ms": run.latency_ms,
            "tokens": {"in": run.token_in, "out": run.token_out},
            "started_at": run.started_at.isoformat(timespec="seconds"),
            "finished_at": run.finished_at.isoformat(timespec="seconds")
            if run.finished_at
            else None,
            "error": run.error,
            "steps": [
                {
                    "seq": step.seq,
                    "agent": step.agent_name,
                    "tool": step.tool_name,
                    "summary": step.output_summary,
                    "latency_ms": step.latency_ms,
                    "status": step.status,
                    "result": step.tool_result,
                    "error": step.error,
                }
                for step in sorted(run.steps, key=lambda row: row.seq)
            ],
        }
    )
