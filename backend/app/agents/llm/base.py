"""LLM 提供方抽象。

项目里有两种实现：
- `openai_provider`：调真实模型（DeepSeek / 通义 / 智谱，都是 OpenAI 兼容接口）；
- `mock_provider`：不联网，返回固定但合理的响应，用于单测和断网演示。

上层代码只依赖这个协议，所以切换模型/切到离线不需要改业务逻辑。
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel


class LLMError(RuntimeError):
    """模型调用或输出解析失败。上层会捕获并降级。"""


@dataclass
class LLMResult:
    data: dict[str, Any]
    text: str = ""
    mode: str = "live"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    extra: dict = field(default_factory=dict)


class LLMProvider(Protocol):
    mode: str

    def json(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        purpose: str = "",
        context: dict | None = None,
    ) -> LLMResult:
        """要求模型输出符合 schema 的 JSON。失败抛 LLMError。"""
        ...
