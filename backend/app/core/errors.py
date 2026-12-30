"""统一异常处理。

所有异常都转成 {code, message, data} 结构，前端只需要处理一种格式。
成功响应的 ok() 在 core/responses.py。
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    """业务异常。抛出它，由下面的处理器转成统一格式。"""

    def __init__(self, message: str, code: int = 1000, http_status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.http_status,
            content={"code": exc.code, "message": exc.message, "data": None},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.status_code, "message": str(exc.detail), "data": None},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        # 把 pydantic 的报错压成一句人话，前端直接展示
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "参数"
        msg = f"{field}: {first.get('msg', '格式不正确')}"
        return JSONResponse(
            status_code=422,
            content={"code": 422, "message": msg, "data": None},
        )

    @app.exception_handler(Exception)
    async def _unknown(_: Request, exc: Exception):
        # 兜底：不让堆栈直接暴露给前端，但服务端必须留下完整堆栈
        logger.error("未处理异常：%s", exc, exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"code": 500, "message": "服务器内部错误", "data": None},
        )
