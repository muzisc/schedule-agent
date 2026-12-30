"""认证相关测试：注册、登录、鉴权失败、越权。"""

from fastapi.testclient import TestClient


def test_register_and_me(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "abcdef", "nickname": "爱丽丝"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["user"]["username"] == "alice"
    assert data["user"]["nickname"] == "爱丽丝"
    token = data["access_token"]

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["data"]["user"]["username"] == "alice"
    # 新用户自动带一份默认偏好
    assert me.json()["data"]["preferences"]["focus_block_min"] == 50


def test_duplicate_username(client: TestClient):
    body = {"username": "bob_dup", "password": "abcdef"}
    assert client.post("/api/auth/register", json=body).status_code == 200
    resp = client.post("/api/auth/register", json=body)
    assert resp.status_code == 409
    assert resp.json()["message"]


def test_login_wrong_password(client: TestClient):
    client.post("/api/auth/register", json={"username": "carol", "password": "abcdef"})
    resp = client.post("/api/auth/login", json={"username": "carol", "password": "wrong"})
    assert resp.status_code == 401
    # 不泄露"用户存在但密码错"
    assert "密码" in resp.json()["message"]


def test_me_without_token(client: TestClient):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_short_password_rejected(client: TestClient):
    resp = client.post("/api/auth/register", json={"username": "dave", "password": "123"})
    assert resp.status_code == 422
    assert "password" in resp.json()["message"]
