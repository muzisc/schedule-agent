"""待办任务：排程算法的输入。

注意这里只做增删改查；"任务排到几点"是计划和排程引擎的事，不在这个文件里。
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_owned
from app.core.constants import TASK_CANCELLED, TASK_DONE, TASK_STATUSES, TASK_TODO
from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.task import Task
from app.models.user import User
from app.schemas.task import TaskIn, TaskOut, TaskUpdate
from app.services import planning_service, task_recovery

router = APIRouter(prefix="/tasks", tags=["任务"])


@router.get("", summary="任务列表")
def list_tasks(
    status: str | None = Query(default=None, description="按状态筛选，留空为全部"),
    overdue: bool | None = Query(default=None, description="只看已逾期（截止时间已过且未完成）"),
    keyword: str | None = Query(default=None, description="按标题模糊搜索"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Task).where(Task.user_id == user.id)
    if status:
        if status not in TASK_STATUSES:
            raise AppError("状态值不合法", code=1405, http_status=422)
        stmt = stmt.where(Task.status == status)
    if overdue:
        stmt = stmt.where(
            Task.deadline.is_not(None),
            Task.deadline < datetime.now(),
            Task.status.notin_([TASK_DONE, TASK_CANCELLED]),
        )
    if keyword:
        stmt = stmt.where(Task.title.like(f"%{keyword}%"))

    # 数据库时间可能只精确到秒，同秒创建的任务按自增 ID 倒序。
    rows = db.scalars(stmt.order_by(Task.created_at.desc(), Task.id.desc())).all()
    return ok([TaskOut.model_validate(r).model_dump() for r in rows])


@router.post("", summary="新增任务")
def create_task(
    body: TaskIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = Task(user_id=user.id, **body.model_dump())
    db.add(task)
    db.commit()
    db.refresh(task)
    return ok(TaskOut.model_validate(task).model_dump(), message="已添加")


@router.patch("/{task_id}", summary="修改任务（可只改部分字段）")
def update_task(
    task_id: int,
    body: TaskUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    planning_service.lock_user(db, user.id)
    task = get_owned(db, Task, task_id, user.id, "任务")

    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] not in TASK_STATUSES:
        raise AppError("状态值不合法", code=1405, http_status=422)

    before = task.status
    estimate = changes.get("estimate_min", task.estimate_min)
    if estimate is None or (before != TASK_DONE and estimate <= task.completed_min):
        raise AppError("预计总时长必须大于已完成时长", 1405, 422)
    if before in (TASK_CANCELLED, TASK_DONE) and changes.get("status", before) not in (TASK_TODO, TASK_CANCELLED, TASK_DONE):
        raise AppError("请先恢复为待办，再重新排程", 1405, 422)
    queued = changes.pop("queued", None)
    for field, value in changes.items():
        setattr(task, field, value)
    if task.status == TASK_DONE:
        task.mark_done()
    elif before == TASK_DONE and task.progress is not None:
        # 重新打开已完成的任务从零开始，取消后恢复则沿用原进度。
        task.progress.completed_min = 0
    if queued is not None:
        if queued and task.status in (TASK_CANCELLED, TASK_DONE):
            raise AppError("请先恢复为待办", 1405, 422)
        task.ensure_progress().queued = queued
    if task.status != before and (task.status in (TASK_CANCELLED, TASK_DONE) or before in (TASK_CANCELLED, TASK_DONE)):
        task_recovery.release(db, user, task)
    db.commit()
    db.refresh(task)
    return ok(TaskOut.model_validate(task).model_dump(), message="已保存")


@router.post("/{task_id}/slots/{item_id}/complete", summary="只完成指定时段")
def complete_slot(
    task_id: int, item_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    planning_service.lock_user(db, user.id)
    task = get_owned(db, Task, task_id, user.id, "任务")
    task_recovery.release(db, user, task, completed_item=item_id)
    db.commit()
    return ok(TaskOut.model_validate(task).model_dump())


@router.delete("/{task_id}", summary="删除任务")
def delete_task(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    planning_service.lock_user(db, user.id)
    task = get_owned(db, Task, task_id, user.id, "任务")
    task_recovery.release(db, user, task)
    planning_service.invalidate_task_drafts(db, user.id, task_id)
    db.delete(task)
    db.commit()
    return ok(None, message="已删除")
