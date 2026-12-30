"""真实模型调用：OpenAI 兼容接口（本项目用 DeepSeek）。

三个工程细节：
1. 用 `response_format={"type": "json_object"}` 让模型直接输出 JSON；
2. 用 pydantic 校验，不合法就带着错误信息重试一次，还不行抛 LLMError 让上层降级；
3. 记录 token 用量，写进 agent_runs，方便报告里算成本。
"""

import json
import logging

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.agents.llm.base import LLMError, LLMResult
from app.core.config import settings

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider:
    mode = "live"

    def __init__(self) -> None:
        api_key = settings.effective_llm_api_key
        if not api_key:
            raise LLMError("没有配置 LLM_API_KEY（或环境变量 DEEPSEEK_API_KEY）")
        self._client = OpenAI(
            api_key=api_key,
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout,
            max_retries=1,
        )
        self._model = settings.llm_model

    def json(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        purpose: str = "",
        context: dict | None = None,
    ) -> LLMResult:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        last_error = ""
        for attempt in range(2):
            if attempt == 1:
                # 第二次把上一次的错误告诉模型，通常就能改对
                messages.append(
                    {
                        "role": "user",
                        "content": f"上一次输出不符合要求：{last_error}。请只输出合法的 JSON。",
                    }
                )
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=1200,
                    response_format={"type": "json_object"},
                )
            except Exception as exc:  # noqa: BLE001 - 网络/SDK 异常统一转成 LLMError
                last_error = str(exc)
                logger.warning("LLM 调用失败（第 %s 次）：%s", attempt + 1, exc)
                continue

            text = (response.choices[0].message.content or "").strip()
            usage = response.usage
            try:
                parsed = schema.model_validate_json(text)
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = str(exc)
                logger.warning("LLM 输出不合 schema（第 %s 次）：%s", attempt + 1, text[:200])
                continue

            return LLMResult(
                data=parsed.model_dump(mode="json"),
                text=text,
                mode="live",
                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                extra={"purpose": purpose, "model": self._model},
            )

        raise LLMError(f"模型输出无法解析：{last_error}")
