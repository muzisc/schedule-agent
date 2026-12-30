"""请求/响应模型（pydantic）。

它们和 ORM 模型是两套东西：
- ORM 模型描述"数据库里长什么样"
- 这里的模型描述"接口收什么、回什么"，还负责校验
分开写的好处是数据库字段变动不会直接把接口暴露出去。
"""

from app.schemas.auth import (
    LoginIn,
    PreferenceIn,
    PreferenceOut,
    RegisterIn,
    TokenOut,
    UserOut,
)
from app.schemas.course import CourseIn, CourseOut, EventIn, EventOut
from app.schemas.task import TaskIn, TaskOut, TaskUpdate

__all__ = [
    "CourseIn",
    "CourseOut",
    "EventIn",
    "EventOut",
    "LoginIn",
    "PreferenceIn",
    "PreferenceOut",
    "RegisterIn",
    "TaskIn",
    "TaskOut",
    "TaskUpdate",
    "TokenOut",
    "UserOut",
]
