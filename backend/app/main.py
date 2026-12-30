"""FastAPI 应用入口。

启动顺序：读配置 → 建 app → 挂中间件 → 注册异常处理 → 挂路由。
lifespan 里启动提醒调度器；关闭时优雅停止。
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import router as api_router
from app.core.config import settings
from app.core.db import engine
from app.core.errors import register_exception_handlers
from app.core.logging import RequestContextMiddleware, setup_logging
from app.core.scheduler import start_scheduler, stop_scheduler
from app.models.task import TaskProgress


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    # 兼容已初始化的课程项目数据库，只补进度表，不修改原任务表。
    TaskProgress.__table__.create(bind=engine, checkfirst=True)
    start_scheduler()
    yield
    stop_scheduler()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="智航助手 —— 多 Agent 个人日程规划（软件工程课程设计）",
        lifespan=lifespan,
    )

    # 注意顺序：后加的在更外层。CORS 放最后，浏览器预检请求才不会被打断。
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/", include_in_schema=False)
    def root():
        return {"code": 0, "message": settings.app_name, "data": {"docs": "/docs"}}

    return app


app = create_app()
