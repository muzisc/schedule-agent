"""知识库接口：检索（RAG 的检索端）+ 文档维护。

返回片段的同时带 `source`，前端展示成"依据：校园通勤指南"。
文档是全局的（不区分用户），单机课程设计不做管理员角色。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.user import User
from app.services import knowledge_service

router = APIRouter(prefix="/knowledge", tags=["知识库"])


class KnowledgeDocIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    category: str = Field(default="general", max_length=30)
    content: str = Field(min_length=10, max_length=5000)
    version: str = Field(default="2026", max_length=20)


@router.get("/docs", summary="知识库文档列表")
def list_docs(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(knowledge_service.list_documents(db))


@router.post("/docs", summary="新增知识库文档（自动切块）")
def create_doc(
    body: KnowledgeDocIn,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = knowledge_service.add_document(
        db,
        title=body.title,
        category=body.category,
        content=body.content,
        version=body.version,
    )
    return ok(doc, message="已加入知识库，下一次检索即可命中")


@router.get("/docs/{doc_id}", summary="知识库文档详情（正文 + 片段）")
def get_doc(
    doc_id: int,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = knowledge_service.get_document(db, doc_id)
    if doc is None:
        raise AppError("知识文档不存在", code=1413, http_status=404)
    return ok(doc)


@router.delete("/docs/{doc_id}", summary="删除知识库文档")
def delete_doc(
    doc_id: int,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not knowledge_service.delete_document(db, doc_id):
        raise AppError("知识文档不存在", code=1413, http_status=404)
    return ok(None, message="已删除")


@router.get("/search", summary="检索制度/校历/通勤说明")
def search(
    q: str = Query(min_length=1, max_length=100),
    top_k: int = Query(default=3, ge=1, le=10),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(knowledge_service.search(db, q, top_k=top_k))
