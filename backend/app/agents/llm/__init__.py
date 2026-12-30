"""按配置选择 LLM 实现。

离线模式直接使用 mock。在线服务初始化抛出 LLMError 时回退到 mock。
运行期间的调用错误由具体节点处理，断网演示可提前选择离线模式。
"""

import logging

from app.agents.llm.base import LLMError, LLMProvider, LLMResult
from app.agents.llm.mock_provider import MockProvider
from app.agents.llm.openai_provider import OpenAICompatibleProvider
from app.core.config import settings

logger = logging.getLogger(__name__)

__all__ = [
    "LLMError",
    "LLMProvider",
    "LLMResult",
    "MockProvider",
    "OpenAICompatibleProvider",
    "get_provider",
]


def get_provider(mode: str | None = None) -> LLMProvider:
    mode = (mode or settings.llm_mode or "mock").lower()
    if mode in ("mock", "offline"):
        return MockProvider()

    try:
        return OpenAICompatibleProvider()
    except LLMError as exc:
        logger.warning("真实模型不可用，降级到 mock：%s", exc)
        return MockProvider()
