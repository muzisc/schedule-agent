"""首页与规划都不能把已逾期的任务混进“待办”。"""

from fastapi.testclient import TestClient


def _create(client, headers, title, deadline):
    response = client.post(
        "/api/tasks",
        json={"title": title, "deadline": deadline, "estimate_min": 30},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def test_dashboard_puts_overdue_out_of_todo(client: TestClient, auth_headers: dict):
    overdue_id = _create(client, auth_headers, "已逾期的任务", "2020-01-01T00:00:00")
    future_id = _create(client, auth_headers, "还没到期的任务", "2099-01-01T00:00:00")

    data = client.get("/api/dashboard", headers=auth_headers).json()["data"]
    assert data["stats"]["overdue"] == 1
    assert data["stats"]["pending"] == 1
    todo_ids = [item["id"] for item in data["todo_tasks"]]
    assert future_id in todo_ids
    assert overdue_id not in todo_ids

    client.patch(
        f"/api/tasks/{overdue_id}",
        json={"status": "cancelled"},
        headers=auth_headers,
    )
    data = client.get("/api/dashboard", headers=auth_headers).json()["data"]
    assert data["stats"]["overdue"] == 0
    assert data["stats"]["pending"] == 1


def test_planning_skips_overdue_tasks(client: TestClient, auth_headers: dict):
    _create(client, auth_headers, "过期任务不要排", "2020-01-01T00:00:00")

    response = client.post(
        "/api/plans/generate",
        json={"goal": "写需求文档", "horizon_days": 7},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    plan = response.json()["data"]

    assert all("过期任务不要排" not in item["title"] for item in plan["items"])
    assert any("已逾期" in warning for warning in plan["warnings"])
