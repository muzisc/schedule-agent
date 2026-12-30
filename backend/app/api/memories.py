"""长期记忆接口。

用户可以看见助手到底记住了什么、并且能删掉——
"可解释"不只是解释计划，也包括解释"我为什么知道这些"。
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.knowledge import Memory
from app.models.user import User
from app.services import memory_service

router = APIRouter(prefix="/memories", tags=["记忆"])


class MemoryIn(BaseModel):
    content: str = Field(min_length=2, max_length=200)
    kind: str = Field(default="preference", description="preference / fact / rule")


@router.get("", summary="我的记忆列表")
def list_memories(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    rows = memory_service.list_all(db, user.id)
    return ok(
        [
            {
                "id": row.id,
                "content": row.content,
                "kind": row.kind,
                "source": row.source,
                "confidence": row.confidence,
                "hit_count": row.hit_count,
                "created_at": row.created_at.isoformat(timespec="minutes")
                if row.created_at
                else None,
            }
            for row in rows
        ]
    )


@router.post("", summary="手动添加一条记忆")
def add_memory(
    body: MemoryIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    memory = memory_service.add(db, user.id, body.content, kind=body.kind, source="user")
    db.commit()
    db.refresh(memory)
    return ok({"id": memory.id}, message="已记住")


@router.delete("/{memory_id}", summary="删除记忆（删除后不再参与排序）")
def delete_memory(
    memory_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    memory = db.get(Memory, memory_id)
    if memory is None or memory.user_id != user.id:
        raise AppError("记忆不存在", code=1410, http_status=404)
    db.delete(memory)
    db.commit()
    return ok(None, message="已删除")
