"""演示用的运行时开关。

作用：演示现场如果网络不好，可以一键把所有 LLM 调用切到 mock，
不用改 .env、不用重启。切换只影响当前进程。
"""

import logging

from app.core.config import settings

logger = logging.getLogger(__name__)

_mock_override: bool | None = None


def set_mock_mode(enabled: bool | None) -> str:
    """enabled=True 强制 mock；False 强制真实；None 恢复配置默认。"""
    global _mock_override
    _mock_override = enabled
    return current_mode()


def current_mode() -> str:
    if _mock_override is True:
        return "mock"
    if _mock_override is False:
        return "live"
    return "mock" if settings.llm_mode.lower() in ("mock", "offline") else "live"
