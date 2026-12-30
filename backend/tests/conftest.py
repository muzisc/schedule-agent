"""测试夹具。

关键点：**先设置环境变量，再导入 app**。
因为 app.core.config 在导入时就把 .env 读进来了，晚一步就来不及了。
测试用临时 SQLite 文件，不碰你本机的 MySQL。
"""

import os
import tempfile

_TMP_DIR = tempfile.mkdtemp(prefix="schedule-agent-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR}/test.db"
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40  # 长度要够，否则 PyJWT 会告警
os.environ["LLM_MODE"] = "mock"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401  注册所有表
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _prepare_database():
    """整个测试会话建一次表，结束后清空。"""
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def db() -> Session:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    """注册一个新用户并返回带 token 的请求头。

    用户名带随机后缀，避免多个测试互相顶掉。
    """
    import uuid

    username = f"user_{uuid.uuid4().hex[:8]}"
    resp = client.post(
        "/api/auth/register",
        json={"username": username, "password": "123456", "nickname": "测试"},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
