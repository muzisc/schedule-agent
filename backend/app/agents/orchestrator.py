"""一次规划的编排器。

职责边界：
- 创建 `agent_runs` 记录（谁、什么时候、花了多久、多少 token）；
- 组装依赖、跑图、收尾；
- 出错时把状态和错误写进库，再向上抛业务异常。

它不关心"怎么排时间"（引擎管）、也不关心"怎么展示"（前端管）。
"""

import logging
import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.agents.graph import build_graph
from app.agents.llm import get_provider
from app.agents.state import RunDeps
from app.agents.steps import StepRecorder
from app.core.config import settings
from app.core.constants import RUN_FAILED, RUN_RUNNING, RUN_SUCCEEDED
from app.core.errors import AppError
from app.core.runtime import current_mode
from app.models.agent import AgentRun
from app.models.user import User
from app.services import planning_service

logger = logging.getLogger(__name__)


class PlanOrchestrator:
    def __init__(
        self,
        db: Session,
        user: User,
        *,
        emit=None,
        cancelled=None,
        horizon_days: int | None = None,
        provider=None,
        parent_plan_id: int | None = None,
    ) -> None:
        self.db = db
        self.user = user
        self.emit = emit or (lambda event, data: None)
        self.cancelled = cancelled or (lambda: False)
        self.horizon_days = horizon_days or settings.default_horizon_days
        self.provider = provider or get_provider(current_mode())
        self.parent_plan_id = parent_plan_id

    def run(self, goal: str) -> dict:
        started_at = datetime.now()
        started = time.perf_counter()

        run = AgentRun(
            user_id=self.user.id,
            goal=goal,
            mode="mock" if self.provider.mode == "mock" else "live",
            status=RUN_RUNNING,
            started_at=started_at,
        )
        self.db.add(run)
        self.db.commit()
        try:
            payload = self._execute(run, goal, started)
            self._check_cancelled()
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            self._mark_failed(run, started, str(exc))
            if isinstance(exc, AppError):
                raise
            logger.exception("规划失败")
            raise AppError("规划失败，请稍后重试", 1500, 500) from exc
        self.emit("done", payload)
        return payload

    def _check_cancelled(self):
        if self.cancelled():
            raise AppError("规划已取消或超时", 1413, 409)

    def _progress(self, event, data):
        self._check_cancelled()
        self.emit(event, data)

    def _execute(self, run, goal, started):
        self._progress(
            "run_started",
            {
                "run_id": run.id,
                "mode": run.mode,
                "goal": goal,
                "model": getattr(self.provider, "_model", "mock"),
            },
        )

        recorder = StepRecorder(self.db, run.id, self._progress)
        deps = RunDeps(
            db=self.db,
            user=self.user,
            provider=self.provider,
            emit=self._progress,
            recorder=recorder,
            horizon_days=self.horizon_days,
            run_id=run.id,
        )

        graph = build_graph(deps)
        state = graph.invoke(
            {"goal": goal, "notes": [], "parent_plan_id": self.parent_plan_id}
        )
        plan_id = state.get("plan_id")
        answer_payload = state.get("answer_payload")
        if plan_id is None and answer_payload is None:
            raise AppError("没有生成计划", code=1501, http_status=500)

        latency_ms = int((time.perf_counter() - started) * 1000)
        run.status = RUN_SUCCEEDED
        run.plan_id = plan_id
        run.finished_at = datetime.now()
        run.latency_ms = latency_ms
        run.token_in = deps.prompt_tokens
        run.token_out = deps.completion_tokens
        self.db.flush()

        # 查询、追问和受阻等情况只返回回答，不生成草稿
        if plan_id is None:
            payload = {
                "kind": "answer",
                "answer_kind": answer_payload.get("kind"),
                "warnings": answer_payload.get("warnings", []),
                "answer": answer_payload.get("answer", ""),
                "items": answer_payload.get("items", []),
                "citations": answer_payload.get("citations", []),
                "date": answer_payload.get("date"),
                "run_id": run.id,
                "mode": run.mode,
                "latency_ms": latency_ms,
                "tokens": {"in": deps.prompt_tokens, "out": deps.completion_tokens},
            }
            return payload

        plan = planning_service.get_plan(self.db, self.user, plan_id)
        payload = planning_service.plan_payload(plan)
        payload.update(
            {
                "run_id": run.id,
                "mode": run.mode,
                "latency_ms": latency_ms,
                "tokens": {"in": deps.prompt_tokens, "out": deps.completion_tokens},
                "explanation": state.get("explanation", ""),
                "warnings": state.get("warnings", []),
                "citations": state.get("citations", []),
                "notes": state.get("notes", []),
                "diff": planning_service.diff_with_parent(self.db, plan),
            }
        )
        return payload

    def _mark_failed(self, run: AgentRun, started: float, error: str) -> None:
        run.status = RUN_FAILED
        run.error = error[:500]
        run.finished_at = datetime.now()
        run.latency_ms = int((time.perf_counter() - started) * 1000)
        self.db.commit()
