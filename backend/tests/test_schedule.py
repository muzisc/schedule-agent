"""课程、日程、首页看板测试。"""

from fastapi.testclient import TestClient


def _course_payload(**overrides) -> dict:
    payload = {
        "name": "软件工程",
        "teacher": "张老师",
        "location": "1 号楼 302",
        "campus": "将军路校区",
        "weekday": 0,
        "start_time": "08:00:00",
        "end_time": "09:40:00",
        "weeks": "1-16",
        "week_type": "all",
        "color": "#409eff",
    }
    payload.update(overrides)
    return payload


def test_course_crud(client: TestClient, auth_headers: dict):
    resp = client.post("/api/courses", json=_course_payload(), headers=auth_headers)
    assert resp.status_code == 200, resp.text
    course_id = resp.json()["data"]["id"]

    listed = client.get("/api/courses", headers=auth_headers).json()["data"]
    assert len(listed) == 1 and listed[0]["name"] == "软件工程"

    updated = client.put(
        f"/api/courses/{course_id}",
        json=_course_payload(name="软件工程（实验）"),
        headers=auth_headers,
    )
    assert updated.json()["data"]["name"] == "软件工程（实验）"

    assert client.delete(f"/api/courses/{course_id}", headers=auth_headers).status_code == 200
    assert client.get("/api/courses", headers=auth_headers).json()["data"] == []


def test_course_time_order_validated(client: TestClient, auth_headers: dict):
    resp = client.post(
        "/api/courses",
        json=_course_payload(start_time="10:00:00", end_time="09:00:00"),
        headers=auth_headers,
    )
    assert resp.status_code == 422


def test_event_crud_and_range_filter(client: TestClient, auth_headers: dict):
    event = {
        "title": "组会",
        "start_at": "2026-11-04T19:00:00",
        "end_at": "2026-11-04T20:30:00",
        "location": "线上",
        "campus": "其他",
        "type": "event",
        "is_fixed": True,
        "note": "",
    }
    created = client.post("/api/events", json=event, headers=auth_headers)
    assert created.status_code == 200, created.text

    # 时间范围不重叠时应查不到
    resp = client.get(
        "/api/events",
        params={"start": "2026-11-10T00:00:00", "end": "2026-11-11T00:00:00"},
        headers=auth_headers,
    )
    assert resp.json()["data"] == []

    resp = client.get(
        "/api/events",
        params={"start": "2026-11-04T00:00:00", "end": "2026-11-05T00:00:00"},
        headers=auth_headers,
    )
    assert len(resp.json()["data"]) == 1


def test_dashboard_returns_shape(client: TestClient, auth_headers: dict):
    client.post("/api/courses", json=_course_payload(), headers=auth_headers)
    client.post(
        "/api/tasks",
        json={"title": "写周报", "priority": 2, "estimate_min": 20},
        headers=auth_headers,
    )

    resp = client.get("/api/dashboard", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    for key in ("today", "courses", "events", "todo_tasks", "stats", "week_load", "next_bus"):
        assert key in data
    assert len(data["week_load"]) == 7
    assert data["stats"]["total"] >= 1


def test_meta_lists_enums(client: TestClient):
    data = client.get("/api/meta").json()["data"]
    assert "将军路校区" in data["campuses"]
    assert "todo" in data["task_statuses"]


def test_semester_start_filters_week_view(client: TestClient, auth_headers: dict):
    pref = client.get("/api/auth/me", headers=auth_headers).json()["data"]["preferences"]
    assert pref["semester_start"] is None

    saved = client.put(
        "/api/auth/me/preferences",
        json={"semester_start": "2026-09-01"},
        headers=auth_headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["semester_start"] == "2026-09-01"

    # 只上第 18 周的课
    client.post("/api/courses", json=_course_payload(weeks="18"), headers=auth_headers)

    # 2026-11-16 是第 12 周，不该出现
    data = client.get(
        "/api/schedule/week", params={"start": "2026-11-16"}, headers=auth_headers
    ).json()["data"]
    assert data["courses"] == []
    assert data["teaching_week"] == {"start": 12, "end": 12}

    # 2026-12-28 是第 18 周，应该出现
    data = client.get(
        "/api/schedule/week", params={"start": "2026-12-28"}, headers=auth_headers
    ).json()["data"]
    assert [course["name"] for course in data["courses"]] == ["软件工程"]
