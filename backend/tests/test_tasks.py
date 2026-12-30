"""任务接口测试：增删改查、筛选、越权隔离。"""

from fastapi.testclient import TestClient


def _create_task(client: TestClient, headers: dict, **overrides) -> dict:
    payload = {
        "title": "写需求文档",
        "note": "第三章",
        "priority": 5,
        "estimate_min": 120,
        "deadline": "2026-11-05T22:00:00",
        "campus": "将军路校区",
        "tags": ["课设"],
    }
    payload.update(overrides)
    resp = client.post("/api/tasks", json=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_create_and_list(client: TestClient, auth_headers: dict):
    created = _create_task(client, auth_headers)
    assert created["id"] > 0
    assert created["status"] == "todo"

    resp = client.get("/api/tasks", headers=auth_headers)
    assert resp.status_code == 200
    titles = [t["title"] for t in resp.json()["data"]]
    assert "写需求文档" in titles


def test_filter_by_status(client: TestClient, auth_headers: dict):
    task = _create_task(client, auth_headers, title="待办A")
    resp = client.get("/api/tasks", params={"status": "done"}, headers=auth_headers)
    assert all(t["status"] == "done" for t in resp.json()["data"])

    client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}, headers=auth_headers)
    resp = client.get("/api/tasks", params={"status": "done"}, headers=auth_headers)
    assert any(t["id"] == task["id"] for t in resp.json()["data"])


def test_filter_overdue(client: TestClient, auth_headers: dict):
    overdue = _create_task(
        client, auth_headers, title="已经逾期", deadline="2020-01-01T00:00:00"
    )
    done = _create_task(client, auth_headers, title="完成了", deadline="2020-01-01T00:00:00")
    future = _create_task(
        client, auth_headers, title="还没到期", deadline="2099-01-01T00:00:00"
    )
    client.patch(f"/api/tasks/{done['id']}", json={"status": "done"}, headers=auth_headers)

    resp = client.get("/api/tasks", params={"overdue": "true"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    ids = {task["id"] for task in resp.json()["data"]}
    assert overdue["id"] in ids
    assert done["id"] not in ids
    assert future["id"] not in ids


def test_patch_partial_fields(client: TestClient, auth_headers: dict):
    task = _create_task(client, auth_headers, title="只改优先级")
    resp = client.patch(
        f"/api/tasks/{task['id']}", json={"priority": 2}, headers=auth_headers
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["priority"] == 2
    # 没传的字段保持不变
    assert resp.json()["data"]["title"] == "只改优先级"


def test_invalid_status_rejected(client: TestClient, auth_headers: dict):
    task = _create_task(client, auth_headers, title="非法状态")
    resp = client.patch(
        f"/api/tasks/{task['id']}", json={"status": "flying"}, headers=auth_headers
    )
    assert resp.status_code == 422


def test_delete(client: TestClient, auth_headers: dict):
    task = _create_task(client, auth_headers, title="待删除")
    assert client.delete(f"/api/tasks/{task['id']}", headers=auth_headers).status_code == 200
    resp = client.get("/api/tasks", headers=auth_headers)
    assert all(t["id"] != task["id"] for t in resp.json()["data"])


def test_cannot_touch_other_users_task(client: TestClient, auth_headers: dict):
    """别人的任务不能读、不能改、不能删——返回 404 而不是 403。"""
    other = client.post(
        "/api/auth/register", json={"username": "intruder", "password": "123456"}
    ).json()["data"]["access_token"]
    other_headers = {"Authorization": f"Bearer {other}"}

    task = _create_task(client, auth_headers, title="别人的任务")
    assert client.delete(f"/api/tasks/{task['id']}", headers=other_headers).status_code == 404
    assert (
        client.patch(
            f"/api/tasks/{task['id']}", json={"priority": 1}, headers=other_headers
        ).status_code
        == 404
    )


def test_cannot_create_with_bad_priority(client: TestClient, auth_headers: dict):
    resp = client.post(
        "/api/tasks",
        json={"title": "越界优先级", "priority": 9, "estimate_min": 30},
        headers=auth_headers,
    )
    assert resp.status_code == 422


def test_newest_first_even_without_deadline(client, auth_headers):
    first = _create_task(client, auth_headers, title="报告初稿")
    latest = _create_task(client, auth_headers, title="报告终稿", deadline=None, priority=1)
    client.patch(f"/api/tasks/{first['id']}", json={"note": "刚修改"}, headers=auth_headers)
    for params in ({}, {"keyword": "报告", "status": "todo"}):
        rows = client.get("/api/tasks", params=params, headers=auth_headers).json()["data"]
        assert [row["id"] for row in rows] == [latest["id"], first["id"]]
