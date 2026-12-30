"""演示辅助接口：查看/切换 mock 模式。

运行模式开关影响当前进程中后续创建的模型服务，所有用户共享。
离线模式使用本地规则，各请求仍按意图选择分支。
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import settings
from app.core.responses import ok
from app.core.runtime import current_mode, set_mock_mode
from app.core.security import get_current_user
from app.models.user import User

router = APIRouter(prefix="/demo", tags=["演示"])


class MockModeIn(BaseModel):
    enabled: bool | None = None  # None = 恢复 .env 里的默认值


@router.get("/status", summary="当前运行模式")
def status(_: User = Depends(get_current_user)):
    return ok(
        {
            "mode": current_mode(),
            "llm_mode_from_env": settings.llm_mode,
            "llm_configured": bool(settings.effective_llm_api_key),
            "model": settings.llm_model,
        }
    )


@router.post("/mock-mode", summary="切换 mock / 真实模型")
def mock_mode(body: MockModeIn, _: User = Depends(get_current_user)):
    mode = set_mock_mode(body.enabled)
    return ok({"mode": mode}, message=f"已切换到 {mode}")
