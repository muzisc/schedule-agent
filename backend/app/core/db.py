"""数据库连接与会话。

接口通过 get_db() 获取会话，流式规划线程和提醒调度任务各自创建会话。
统一使用同步 SQLAlchemy，并按 SQLite 或 MySQL 配置连接参数。
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


def _build_engine():
    """MySQL 与 SQLite 各有一两个必须的怪参数，集中在这里处理。"""
    if settings.is_sqlite:
        # SQLite 默认禁止跨线程使用连接，FastAPI 线程池会踩到，需要关掉
        return create_engine(
            settings.database_url,
            connect_args={"check_same_thread": False},
            echo=False,
        )
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,  # 连接空闲太久被 MySQL 断开时自动重连
        pool_recycle=3600,
        echo=False,
    )


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求一个 session，结束时一定关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
