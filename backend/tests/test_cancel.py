"""取消计划里的任务：重排时移除，并采用后把任务置为已取消。"""

from fastapi.testclient import TestClient


def _generate(client, headers, goal):
    response = client.post(
        "/api/plans/generate",
        json={"goal": goal, "horizon_days": 7},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_cancel_removes_item_and_cancels_task(client: TestClient, auth_headers: dict):
    first = _generate(client, auth_headers, "明天下午六点去D3教学楼")
    assert first["items"], first
    client.post(f"/api/plans/{first['id']}/apply", headers=auth_headers)

    tasks = client.get("/api/tasks", headers=auth_headers).json()["data"]
    target = next(task for task in tasks if "D3" in task["title"])

    second = _generate(client, auth_headers, "取消明天去D3的计划")
    assert second["items"] == []
    assert any("D3" in title for title in second["cancelled"])
    assert any("D3" in title for title in second["metrics"]["cancelled_titles"])
    assert any("D3" in item["title"] for item in second["diff"]["removed"])

    applied = client.post(f"/api/plans/{second['id']}/apply", headers=auth_headers)
    assert applied.status_code == 200, applied.text

    cancelled = client.get("/api/tasks?status=cancelled", headers=auth_headers).json()["data"]
    assert any(task["id"] == target["id"] for task in cancelled)


def test_cancel_without_match_warns(client: TestClient, auth_headers: dict):
    plan = _generate(client, auth_headers, "取消不存在的计划")
    assert any("没找到" in warning for warning in plan["warnings"])
