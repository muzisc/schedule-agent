"""规划工作流共注册 10 个节点，每次请求按意图选择分支。

    router → responder → END（查询或闲聊）
           → fixed / cancel → 直接回答或进入 persist
           → planner → 直接回答或进入 scheduler → validator

普通任务有硬冲突时，validator 先转到 repairer，再进入 narrator。
无硬冲突时直接进入 narrator。修复轮次由排程引擎内部控制。
narrator → persist → END 只保存草稿，用户确认走独立的采用接口。
条件边将路由标签映射到实际节点名。
"""

from langgraph.graph import END, StateGraph

from app.agents import cancellation, nodes
from app.agents.state import PlanState, RunDeps
from app.services import appointments


def _after_router(state: PlanState) -> str:
    """查日程/闲聊不进入排程链路：直接用结构化数据回答，避免把问题当成任务。"""
    if state.get("intent") == "cancel":
        return "cancel"
    if state.get("intent") == "fixed":
        return "fixed"
    return "respond" if state.get("intent") in ("query", "chat") else "planner"


def _after_validate(state: PlanState) -> str:
    return "repair" if state.get("has_hard") else "narrate"


def build_graph(deps: RunDeps):
    builder = StateGraph(PlanState)

    builder.add_node("cancel", lambda state: cancellation.propose(deps, state))
    builder.add_node("fixed", lambda state: appointments.schedule(deps, state))
    builder.add_node("router", lambda state: nodes.router(deps, state))
    builder.add_node("responder", lambda state: nodes.responder(deps, state))
    builder.add_node("planner", lambda state: nodes.planner(deps, state))
    builder.add_node("scheduler", lambda state: nodes.scheduler(deps, state))
    builder.add_node("validator", lambda state: nodes.validator(deps, state))
    builder.add_node("repairer", lambda state: nodes.repairer(deps, state))
    builder.add_node("narrator", lambda state: nodes.narrator(deps, state))
    builder.add_node("persist", lambda state: nodes.persist(deps, state))

    builder.set_entry_point("router")
    builder.add_conditional_edges(
        "router", _after_router,
        {"respond": "responder", "planner": "planner", "fixed": "fixed", "cancel": "cancel"}
    )
    for node in ("fixed", "cancel"):
        builder.add_conditional_edges(
            node, lambda state: "ask" if state.get("answer_payload") else "save",
            {"ask": END, "save": "persist"},
        )
    builder.add_edge("responder", END)
    builder.add_conditional_edges(
        "planner", lambda state: "existing" if state.get("answer_payload") else "schedule",
        {"existing": END, "schedule": "scheduler"},
    )
    builder.add_edge("scheduler", "validator")
    builder.add_conditional_edges(
        "validator", _after_validate, {"repair": "repairer", "narrate": "narrator"}
    )
    builder.add_edge("repairer", "narrator")
    builder.add_edge("narrator", "persist")
    builder.add_edge("persist", END)

    return builder.compile()
