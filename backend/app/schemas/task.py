"""待办任务的请求/响应模型。

TaskUpdate 的字段全部可选：前端改一条任务时可能只改状态，不必把整条都传回来。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError


class TaskFields(BaseModel):
    @field_validator("title", check_fields=False)
    @classmethod
    def validate_title(cls, value):
        if not value or not value.strip():
            raise PydanticCustomError("blank_title", "任务标题不能为空")
        return value.strip()


class TaskIn(TaskFields):
    title: str = Field(min_length=1, max_length=120)
    note: str = ""
    priority: int = Field(default=3, ge=1, le=5, description="1 最低，5 最高")
    estimate_min: int = Field(default=60, ge=5, le=600, description="预计耗时（分钟）")
    deadline: datetime | None = None
    earliest_start: datetime | None = None
    campus: str = ""
    tags: list[str] = Field(default_factory=list)


class TaskUpdate(TaskFields):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    note: str | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    estimate_min: int | None = Field(default=None, ge=5, le=600)
    deadline: datetime | None = None
    earliest_start: datetime | None = None
    campus: str | None = None
    tags: list[str] | None = None
    status: str | None = None
    queued: bool = False

    @field_validator("note", "priority", "estimate_min", "campus", "tags", "status")
    @classmethod
    def reject_null(cls, value):
        # 未传字段不触发校验。只有两个日期字段允许用 null 清空。
        if value is None:
            raise PydanticCustomError("null_task_field", "该字段不能为 null")
        return value


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    note: str
    priority: int
    estimate_min: int
    deadline: datetime | None
    earliest_start: datetime | None
    status: str
    campus: str
    tags: list[str]
    created_by: str
    created_at: datetime
    queued: bool
    completed_min: int
    remaining_min: int
