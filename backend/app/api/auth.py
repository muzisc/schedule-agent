"""注册、登录、当前用户、个人偏好。"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.user import User, UserPreference
from app.schemas.auth import (
    LoginIn,
    PreferenceIn,
    PreferenceOut,
    RegisterIn,
    TokenOut,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["认证"])


def _issue_token(user: User) -> dict:
    token = create_access_token(user.id)
    payload = TokenOut(
        access_token=token,
        user=UserOut.model_validate(user),
    )
    return payload.model_dump()


@router.post("/register", summary="注册并直接登录")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    exists = db.scalar(select(User).where(User.username == body.username))
    if exists is not None:
        raise AppError("这个登录名已经被占用了", code=1401, http_status=409)

    user = User(
        username=body.username,
        email=body.email,
        nickname=body.nickname or body.username,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    db.flush()  # 先拿到自增 id，再建偏好

    # 每个新用户都给一份默认偏好，排程算法就不用到处判空
    db.add(UserPreference(user_id=user.id))
    db.commit()
    db.refresh(user)
    return ok(_issue_token(user), message="注册成功")


@router.post("/login", summary="登录")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username))
    # 用户名错和密码错给同一句提示，避免被用来探测账号是否存在
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError("用户名或密码不正确", code=1402, http_status=401)
    return ok(_issue_token(user), message="登录成功")


@router.get("/me", summary="当前登录用户")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    if pref is None:
        pref = UserPreference(user_id=user.id)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return ok(
        {
            "user": UserOut.model_validate(user).model_dump(),
            "preferences": PreferenceOut.model_validate(pref).model_dump(),
        }
    )


@router.put("/me/preferences", summary="更新个人偏好")
def update_preferences(
    body: PreferenceIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    if pref is None:
        pref = UserPreference(user_id=user.id)
        db.add(pref)

    data = body.model_dump()
    semester_start = data.pop("semester_start", None)
    avoid_noon = bool(data.pop("avoid_noon", False))
    for field, value in data.items():
        setattr(pref, field, value)

    # semester_start / avoid_noon 没有独立列，存进 extra JSON
    extra = dict(pref.extra or {})
    if semester_start:
        extra["semester_start"] = semester_start.isoformat()
    else:
        extra.pop("semester_start", None)
    if avoid_noon:
        extra["avoid_noon"] = True
    else:
        extra.pop("avoid_noon", None)
    pref.extra = extra

    db.commit()
    db.refresh(pref)
    return ok(PreferenceOut.model_validate(pref).model_dump(), message="已保存")
