"""助手问答接口：查课程、班车、知识库。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.user import User
from app.services import qa_service

router = APIRouter(prefix="/assistant", tags=["助手问答"])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=200)


@router.post("/ask", summary="问助手一个简单问题")
def ask(
    body: AskIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ok(qa_service.answer(db, user, body.question))
