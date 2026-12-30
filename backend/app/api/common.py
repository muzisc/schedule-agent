"""路由层共用的小工具。"""

from typing import TypeVar

from sqlalchemy.orm import Session

from app.core.errors import AppError

T = TypeVar("T")


def get_owned(db: Session, model: type[T], obj_id: int, user_id: int, name: str = "记录") -> T:
    """按 id 取记录，并校验属于当前用户。

    越权访问统一返回 404 而不是 403：不告诉对方"这条记录存在但不是你的"。
    """
    obj = db.get(model, obj_id)
    if obj is None or getattr(obj, "user_id", None) != user_id:
        raise AppError(f"{name}不存在", code=1404, http_status=404)
    return obj
