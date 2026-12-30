"""认证与用户相关的请求/响应模型。"""

from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=50, description="登录名")
    password: str = Field(min_length=6, max_length=64, description="密码，至少 6 位")
    email: str = Field(default="", max_length=120)
    nickname: str = Field(default="", max_length=50)


class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    nickname: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PreferenceIn(BaseModel):
    """排程用的个人参数；不传就用默认值。"""

    wake_time: time = time(7, 30)
    sleep_time: time = time(23, 30)
    focus_block_min: int = Field(default=50, ge=15, le=240)
    buffer_min: int = Field(default=10, ge=0, le=60)
    daily_limit_min: int = Field(default=360, ge=60, le=900)
    avoid_weekend: bool = False
    avoid_noon: bool = False
    # 学期第一周第一天；用来判断课程第几周生效（存在 extra JSON 里）
    semester_start: date | None = None


class PreferenceOut(PreferenceIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
