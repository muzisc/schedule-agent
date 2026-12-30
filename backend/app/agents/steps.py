"""步骤记录器：把每个 Agent 节点干了什么写进数据库，并推给前端。

两件事一起做：
1. 落库 `agent_steps`——用于"运行回放"和报告里的性能数据；
2. 回调 emit——用于 SSE 实时显示执行链路。

刻意不存完整 prompt：只存摘要 + 结构化结果，既够复盘又不至于把库撑爆。
"""

import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.agent import AgentStep


class StepRecorder:
    def __init__(self, db: Session, run_id: int, emit) -> None:
        self.db = db
        self.run_id = run_id
        self.emit = emit
        self.seq = 0
        self._started_at: dict[int, float] = {}

    def begin(self, agent: str, summary: str, **extra) -> int:
        self.seq += 1
        self._started_at[self.seq] = time.perf_counter()
        self.emit(
            "step_started",
            {
                "seq": self.seq,
                "agent": agent,
                "summary": summary,
                "at": datetime.now().isoformat(timespec="seconds"),
                **extra,
            },
        )
        return self.seq

    def end(
        self,
        seq: int,
        agent: str,
        summary: str,
        *,
        tool_name: str = "",
        tool_args: dict | None = None,
        tool_result: dict | None = None,
        status: str = "ok",
        error: str = "",
    ) -> None:
        started = self._started_at.pop(seq, time.perf_counter())
        latency = int((time.perf_counter() - started) * 1000)

        self.db.add(
            AgentStep(
                run_id=self.run_id,
                seq=seq,
                agent_name=agent,
                action="step",
                tool_name=tool_name,
                tool_args=tool_args or {},
                tool_result=tool_result or {},
                input_summary="",
                output_summary=summary,
                latency_ms=latency,
                status=status,
                error=error,
            )
        )
        # 由编排器统一提交步骤、草稿和运行状态。失败时回滚。

        self.emit(
            "step_finished",
            {
                "seq": seq,
                "agent": agent,
                "summary": summary,
                "latency_ms": latency,
                "status": status,
                "error": error,
                "tool": tool_name,
                "result": tool_result or {},
            },
        )

    def fail(self, seq: int, agent: str, message: str) -> None:
        self.end(seq, agent, f"失败：{message}", status="error", error=message)
