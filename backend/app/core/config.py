"""应用配置。

为什么单独一个文件：所有"可能变的东西"（数据库地址、密钥、用哪个大模型）
都集中在这里，后面切换环境只改 .env，不动业务代码。
"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ 目录，用来定位 .env 和 sqlite 文件
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """读取 .env / 环境变量。字段名小写，环境变量名大写，pydantic 自动匹配。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "智航助手"
    api_prefix: str = "/api"

    # 无环境配置时回退到 MySQL，Windows 安装脚本会在 .env 中指定 SQLite。
    database_url: str = (
        "mysql+pymysql://root:123456@127.0.0.1:3306/schedule_agent?charset=utf8mb4"
    )

    # 长度至少 32 字节，PyJWT 对更短的 HMAC 密钥会给安全告警
    jwt_secret: str = "dev-only-secret-change-me-32-bytes-minimum"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 7 * 24 * 60

    timezone: str = "Asia/Shanghai"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # mock = 离线预置响应（演示兜底）；openai = 调真实 OpenAI 兼容接口
    llm_mode: str = "mock"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_timeout: int = 40

    # 规划 horizon 与提醒提前量
    default_horizon_days: int = 7
    remind_before_min: int = 10

    @property
    def effective_llm_api_key(self) -> str:
        """优先用 .env 里的 LLM_API_KEY，没有就退回系统环境变量 DEEPSEEK_API_KEY。"""
        return self.llm_api_key or os.environ.get("DEEPSEEK_API_KEY", "")

    @property
    def cors_origin_list(self) -> list[str]:
        """把逗号分隔的字符串拆成列表，给 CORSMiddleware 用。"""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """缓存一份，避免每次请求都读 .env。"""
    return Settings()


settings = get_settings()
