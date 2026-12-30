"""统一响应格式。

前端只认一种结构：{code, message, data}。code=0 表示成功。
"""

from typing import Any


def ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    """构造成功响应。路由里直接 return ok(数据)。"""
    return {"code": 0, "message": message, "data": data}
