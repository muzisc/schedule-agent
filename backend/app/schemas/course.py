"""课程与固定日程的请求/响应模型。"""

from datetime import datetime, time

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    teacher: str = ""
    location: str = ""
    campus: str = ""
    weekday: int = Field(ge=0, le=6, description="0=周一 ... 6=周日")
    start_time: time
    end_time: time
    weeks: str = "1-16"
    week_type: str = "all"
    color: str = "#409eff"

    @model_validator(mode="after")
    def _check_order(self):
        if self.end_time <= self.start_time:
            raise ValueError("下课时间必须晚于上课时间")
        return self


class CourseOut(CourseIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    start_at: datetime
    end_at: datetime
    location: str = ""
    campus: str = ""
    type: str = "event"
    is_fixed: bool = True
    note: str = ""

    @model_validator(mode="after")
    def _check_order(self):
        if self.end_at <= self.start_at:
            raise ValueError("结束时间必须晚于开始时间")
        return self


class EventOut(EventIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    related_event_ids: list[int] = Field(default_factory=list)
