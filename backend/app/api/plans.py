"""计划相关接口：生成（同步 / 流式）、查看、采用、放弃、反馈。

流式接口是演示的"主屏"：前端一边收 SSE，一边把 Agent 每一步画出来。
实现上用"工作线程 + 队列"——同步代码更好读，也避免了在 LangGraph 里混用 asyncio。
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from queue import Empty, Queue
from threading import Event, Lock
from time import monotonic

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agents.orchestrator import PlanOrchestrator
from app.core.constants import PLAN_ACTIVE, PLAN_DRAFT
from app.core.db import SessionLocal, get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.plan import Plan
from app.models.reminder import Feedback
from app.models.user import User, UserPreference
from app.services import memory_service, planning_service, task_recovery

router = APIRouter(prefix="/plans", tags=["计划"])


MAX_RUNS = 4
STREAM_TIMEOUT = 120
_pool = ThreadPoolExecutor(max_workers=MAX_RUNS, thread_name_prefix="planner")
_running: set[int] = set()
_guard = Lock()


def _admit(user_id):
    with _guard:
        if user_id in _running or len(_running) >= MAX_RUNS:
            raise AppError("已有规划正在执行，请稍后重试", 1414, 429)
        _running.add(user_id)


def _release(user_id):
    with _guard:
        _running.discard(user_id)


class GenerateIn(BaseModel):
    goal: str = Field(min_length=2, max_length=500, description="一句话描述要安排什么")
    horizon_days: int = Field(default=7, ge=1, le=14)
    parent_plan_id: int | None = Field(
        default=None, description="重排时带上上一版计划，用于沿用任务和生成差异"
    )


class RescheduleIn(BaseModel):
    task_ids: list[int] = Field(min_length=1, max_length=100)
    start: date | None = None
    horizon_days: int = Field(default=7, ge=1, le=14)


@router.post("/reschedule", summary="只重排所选普通任务，确认前不更改日历")
def reschedule(
    body: RescheduleIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ids = list(dict.fromkeys(body.task_ids))
    return ok(task_recovery.preview(db, user, ids, body.start, body.horizon_days))


class FeedbackIn(BaseModel):
    rating: int = Field(default=3, ge=1, le=5)
    tags: str = Field(default="", max_length=100)
    comment: str = Field(default="", max_length=300)


class ApplyIn(BaseModel):
    """采用计划时，可以只采用选中的条目；不传表示全部采用。"""

    item_ids: list[int] | None = None


def _sse(event: str, data: dict) -> str:
    """SSE 帧格式：event 行 + data 行 + 空行。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/generate", summary="生成计划（同步）")
def generate(
    body: GenerateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.parent_plan_id is not None:
        planning_service.get_plan(db, user, body.parent_plan_id)
    orchestrator = PlanOrchestrator(
        db, user, horizon_days=body.horizon_days, parent_plan_id=body.parent_plan_id
    )
    user_id = user.id
    _admit(user_id)
    try:
        payload = orchestrator.run(body.goal)
    finally:
        _release(user_id)
    message = "已直接回答" if payload.get("kind") == "answer" else "计划已生成"
    return ok(payload, message=message)


@router.post("/generate/stream", summary="生成计划（SSE 流式，可看到 Agent 每一步）")
def generate_stream(
    body: GenerateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.parent_plan_id is not None:
        planning_service.get_plan(db, user, body.parent_plan_id)

    user_id = user.id
    parent_plan_id = body.parent_plan_id
    db.close()  # SSE 等待期间释放认证查询占用的连接
    queue: Queue = Queue()
    stopped = Event()
    deadline = monotonic() + STREAM_TIMEOUT

    def cancelled():
        return stopped.is_set() or monotonic() >= deadline

    def emit(event: str, data: dict) -> None:
        nonlocal deadline
        # 按连续无进度的时间计时，长任务仍有进展时允许继续。
        deadline = monotonic() + STREAM_TIMEOUT
        queue.put((event, data))

    def worker() -> None:
        try:
            with SessionLocal() as session:
                db_user = session.get(User, user_id)
                if db_user is None:
                    raise AppError("用户不存在", 1408, 404)
                PlanOrchestrator(
                    session, db_user, emit=emit, cancelled=cancelled,
                    horizon_days=body.horizon_days, parent_plan_id=parent_plan_id,
                ).run(body.goal)
        except AppError as exc:
            emit("error", {"message": exc.message})
        except Exception:
            emit("error", {"message": "规划失败，请稍后重试"})

    async def event_stream():
        # 客户端断开时 Starlette 取消异步迭代。运行名额由工作线程完成时释放。
        try:
            while True:
                try:
                    event, data = queue.get_nowait()
                except Empty:
                    if cancelled():
                        yield _sse("error", {"message": "生成超时，请重试"})
                        return
                    await asyncio.sleep(0.05)
                    continue
                yield _sse(event, data)
                if event in ("done", "error"):
                    return
        finally:
            stopped.set()

    _admit(user_id)
    try:
        future = _pool.submit(worker)
    except Exception:
        _release(user_id)
        raise
    future.add_done_callback(lambda _: _release(user_id))

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("", summary="计划列表")
def list_plans(
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Plan)
        .options(selectinload(Plan.items))  # 列表里要显示条目数，一次查完
        .where(Plan.user_id == user.id)
        .order_by(Plan.id.desc())
        .limit(limit)
    ).all()
    return ok(
        [
            {
                "id": plan.id,
                "version": plan.version,
                "status": plan.status,
                "goal": plan.goal,
                "summary": plan.summary,
                "horizon_start": plan.horizon_start.isoformat(),
                "horizon_end": plan.horizon_end.isoformat(),
                "created_at": plan.created_at.isoformat(timespec="minutes") if plan.created_at else None,
                "item_count": len(plan.items),
            }
            for plan in rows
        ]
    )


@router.get("/active", summary="当前生效的计划")
def active_plan(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    plan = planning_service.latest_plan(db, user, PLAN_ACTIVE)
    if plan is None:
        return ok(None)
    payload = planning_service.plan_payload(plan)
    if slot := planning_service.freed_slot(db, plan):
        payload["metrics"]["freed_slot"] = slot
    return ok(payload)


@router.get("/draft", summary="最近一份草稿（刷新页面后恢复界面）")
def draft_plan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plan = planning_service.latest_plan(db, user, PLAN_DRAFT)
    if plan is None:
        return ok(None)
    payload = planning_service.plan_payload(plan)
    payload["diff"] = planning_service.diff_with_parent(db, plan)
    return ok(payload)


@router.get("/{plan_id}", summary="计划详情")
def plan_detail(
    plan_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plan = planning_service.get_plan(db, user, plan_id)
    payload = planning_service.plan_payload(plan)
    payload["diff"] = planning_service.diff_with_parent(db, plan)
    return ok(payload)


@router.post("/{plan_id}/apply", summary="采用计划（可只采用选中的安排）")
def apply_plan(
    plan_id: int,
    body: ApplyIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plan = planning_service.lock_plan(db, user.id, plan_id)
    try:
        result = planning_service.apply_plan(
            db, user, plan, item_ids=body.item_ids if body else None
        )
    except Exception:
        db.rollback()
        raise
    return ok(result, message="已采用，提醒已设置")


@router.post("/{plan_id}/discard", summary="放弃草稿")
def discard_plan(
    plan_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plan = planning_service.lock_plan(db, user.id, plan_id)
    planning_service.discard_plan(db, user, plan)
    return ok(None, message="已放弃")


@router.post("/{plan_id}/feedback", summary="对计划提意见，助手会学到一条偏好")
def feedback(
    plan_id: int,
    body: FeedbackIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plan = planning_service.get_plan(db, user, plan_id)
    db.add(
        Feedback(
            user_id=user.id,
            plan_id=plan.id,
            rating=body.rating,
            tags=body.tags,
            comment=body.comment,
        )
    )
    learned = memory_service.learn_from_feedback(db, user.id, body.tags, body.comment)

    # 反馈里明确说"要睡午觉/不要中午排"时，顺便把这条偏好落到设置里。
    # 只有标签明确选了“睡午觉”，或评论是“以后/每次都……”这种长期说法才改全局设置；
    # 某一天临时说的“中午我要睡午觉”不改全局偏好。
    feedback_text = f"{body.tags} {body.comment}"
    if any(word in feedback_text for word in ("中午", "午休", "午觉")) and (
        body.tags.strip() == "睡午觉"
        or memory_service.is_recurring_preference(feedback_text)
    ):
        pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
        if pref is None:
            pref = UserPreference(user_id=user.id)
            db.add(pref)
        extra = dict(pref.extra or {})
        extra["avoid_noon"] = True
        pref.extra = extra

    db.commit()

    # 给前端一个可以直接拿去重排的句子：保留原目标，再把这次的意见拼上
    base_goal = plan.goal.split("；按这些意见重排：", 1)[0].strip()
    detail = "；".join(part for part in (body.tags.strip(), body.comment.strip()) if part)
    suffix = f"；按这些意见重排：{detail}" if detail else ""
    suggested_goal = (base_goal[: max(0, 500 - len(suffix))] + suffix)[:500]
    return ok(
        {
            "learned": learned,
            "suggested_goal": suggested_goal,
            "parent_plan_id": plan.id,
        },
        message="已记录",
    )
