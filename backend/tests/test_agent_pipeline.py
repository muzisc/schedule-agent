"""Agent 全链路测试（全程 mock，不联网）。

覆盖：生成计划 → 采用 → 建提醒 → 触发提醒 → 反馈学习 → 重排对比。
这类测试比单元测试慢一点（几秒），但能保证"接口 + 图 + 引擎 + 数据库"真的接上了。
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client_with_seed(client: TestClient) -> TestClient:
    """注册一个用户，并给他录入一门课、几件待办和一条校车班次。"""
    import uuid

    username = f"planner_{uuid.uuid4().hex[:8]}"
    token = client.post(
        "/api/auth/register", json={"username": username, "password": "123456"}
    ).json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 课程：每个工作日都有上午课
    for weekday in range(5):
        client.post(
            "/api/courses",
            json={
                "name": "软件工程",
                "weekday": weekday,
                "start_time": "08:00:00",
                "end_time": "09:40:00",
                "campus": "将军路校区",
            },
            headers=headers,
        )

    client.post(
        "/api/tasks",
        json={"title": "写需求文档", "priority": 5, "estimate_min": 120},
        headers=headers,
    )

    # 校车：将军路 → 明故宫。整个测试会话共用一个库，只插一次，
    # 否则每个用例都插一对，会把"今天还有哪些班车"的结果挤满。
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models.bus import BusSchedule

    with SessionLocal() as db:
        exists = db.scalar(select(BusSchedule.id).where(BusSchedule.route == "测试线"))
        if exists is None:
            db.add(
                BusSchedule(
                    route="测试线",
                    from_campus="将军路校区",
                    to_campus="明故宫校区",
                    depart_at=__import__("datetime").time(10, 0),
                    arrive_at=__import__("datetime").time(10, 35),
                    weekday_mask="1234567",
                )
            )
            db.add(
                BusSchedule(
                    route="测试线",
                    from_campus="明故宫校区",
                    to_campus="将军路校区",
                    depart_at=__import__("datetime").time(13, 0),
                    arrive_at=__import__("datetime").time(13, 35),
                    weekday_mask="1234567",
                )
            )
            db.commit()

    client.headers.update(headers)
    return client


def test_generate_plan_mock(client_with_seed: TestClient):
    resp = client_with_seed.post(
        "/api/plans/generate",
        json={"goal": "下周一把需求文档写完，每天最多两小时", "horizon_days": 7},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    assert data["mode"] == "mock"
    assert data["items"], "至少要排出一条"
    assert data["id"] > 0
    assert data["explanation"]

    # 所有条目必须落在未来 7 天内
    today = date.today()
    for item in data["items"]:
        start = item["start"][:10]
        assert today.isoformat() <= start <= (today + timedelta(days=7)).isoformat()


def test_generate_avoids_course_time(client_with_seed: TestClient):
    data = client_with_seed.post(
        "/api/plans/generate", json={"goal": "写需求文档", "horizon_days": 7}
    ).json()["data"]

    course_start = 8 * 60
    course_end = 9 * 60 + 40
    for item in data["items"]:
        hour, minute = map(int, item["start"][11:16].split(":"))
        minutes = hour * 60 + minute
        if item["start"][:10] in data["metrics"]["per_day"]:
            # 只检查工作日的 08:00-09:40 不被占用
            weekday = date.fromisoformat(item["start"][:10]).weekday()
            if weekday < 5:
                assert not (course_start <= minutes < course_end), item


def test_apply_creates_reminders_and_notifications(client_with_seed: TestClient):
    plan = client_with_seed.post(
        "/api/plans/generate", json={"goal": "写需求文档", "horizon_days": 7}
    ).json()["data"]

    applied = client_with_seed.post(f"/api/plans/{plan['id']}/apply").json()["data"]
    assert applied["status"] == "active"
    assert applied["reminders"] > 0

    fired = client_with_seed.post("/api/reminders/demo-fire").json()
    assert fired["code"] == 0
    assert fired["data"]["sent"] == 1

    notifications = client_with_seed.get("/api/notifications").json()["data"]
    assert len(notifications) >= 1


def test_feedback_learns_memory_and_replan(client_with_seed: TestClient):
    plan = client_with_seed.post(
        "/api/plans/generate", json={"goal": "复习操作系统第 4 章", "horizon_days": 7}
    ).json()["data"]
    assert plan["items"], "第一版应该有安排"
    assert plan["parent_plan_id"] is None

    fb = client_with_seed.post(
        f"/api/plans/{plan['id']}/feedback",
        json={"rating": 2, "tags": "太满", "comment": "每天最多两小时"},
    ).json()["data"]
    assert fb["learned"], "应该从反馈里学到至少一条偏好"
    assert "复习操作系统第 4 章" in fb["suggested_goal"]
    assert fb["parent_plan_id"] == plan["id"]

    memories = client_with_seed.get("/api/memories").json()["data"]
    assert any("太满" in memory["content"] for memory in memories)

    # 带 parent_plan_id 重排：要沿用上一版草稿里的任务，并给出和上一版的差异
    replan = client_with_seed.post(
        "/api/plans/generate",
        json={
            "goal": fb["suggested_goal"],
            "horizon_days": 7,
            "parent_plan_id": plan["id"],
        },
    ).json()["data"]
    assert replan["version"] >= 2
    assert replan["items"], "重排后不能是空计划"
    assert replan["parent_plan_id"] == plan["id"]
    assert replan["diff"] is not None
    assert any("复习操作系统" in item["title"] for item in replan["items"])


def test_feedback_noon_persists_preference(client: TestClient, auth_headers: dict):
    plan = client.post(
        "/api/plans/generate",
        json={"goal": "写实验报告", "horizon_days": 7},
        headers=auth_headers,
    ).json()["data"]
    client.post(
        f"/api/plans/{plan['id']}/feedback",
        json={"rating": 3, "tags": "睡午觉", "comment": "不要中午排"},
        headers=auth_headers,
    )
    pref = client.get("/api/auth/me", headers=auth_headers).json()["data"]["preferences"]
    assert pref["avoid_noon"] is True


def test_one_off_noon_comment_is_not_saved_as_preference(client: TestClient, auth_headers: dict):
    """某一天说“中午要睡午觉”，不能变成以后每次的长期偏好。"""
    plan = client.post(
        "/api/plans/generate",
        json={"goal": "周五去天目湖", "horizon_days": 7},
        headers=auth_headers,
    ).json()["data"]
    client.post(
        f"/api/plans/{plan['id']}/feedback",
        json={"rating": 3, "tags": "", "comment": "周五中午我要睡午觉"},
        headers=auth_headers,
    )
    memories = client.get("/api/memories", headers=auth_headers).json()["data"]
    assert not any("睡午觉" in memory["content"] for memory in memories)
    pref = client.get("/api/auth/me", headers=auth_headers).json()["data"]["preferences"]
    assert pref["avoid_noon"] is False


def test_stream_replan_links_parent(client_with_seed: TestClient):
    plan = client_with_seed.post(
        "/api/plans/generate", json={"goal": "复习操作系统第 4 章", "horizon_days": 7}
    ).json()["data"]

    resp = client_with_seed.post(
        "/api/plans/generate/stream",
        json={
            "goal": f"{plan['goal']}；按这些意见重排：每天最多两小时",
            "horizon_days": 7,
            "parent_plan_id": plan["id"],
        },
    )
    assert resp.status_code == 200, resp.text
    assert "event: done" in resp.text
    assert f'"parent_plan_id": {plan["id"]}' in resp.text


def test_run_detail_has_steps(client_with_seed: TestClient):
    data = client_with_seed.post(
        "/api/plans/generate", json={"goal": "写需求文档", "horizon_days": 7}
    ).json()["data"]

    run = client_with_seed.get(f"/api/runs/{data['run_id']}").json()["data"]
    agents = [step["agent"] for step in run["steps"]]
    assert agents[0] == "router"
    assert "scheduler" in agents
    assert "persist" in agents
    assert run["status"] == "succeeded"


def test_query_intent_answers_without_creating_plan(client_with_seed: TestClient):
    """规划页里问"今天有哪些课"时，应该走 responder 分支而不是排一件叫这句话的任务。"""
    resp = client_with_seed.post(
        "/api/plans/generate", json={"goal": "今天有哪些课吗", "horizon_days": 7}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    assert data["kind"] == "answer"
    assert data["answer_kind"] == "courses"
    assert data["answer"]
    assert all(row["kind"] == "course" for row in data["items"])
    assert client_with_seed.get("/api/plans/draft").json()["data"] is None

    run = client_with_seed.get(f"/api/runs/{data['run_id']}").json()["data"]
    assert [step["agent"] for step in run["steps"]] == ["router", "responder"]
    assert run["status"] == "succeeded"
    assert run["plan_id"] is None


def test_new_plan_cancels_old_reminders_and_unplans_dropped_task(
    client_with_seed: TestClient,
):
    """采用新计划后：旧计划的待发提醒作废，没进新计划的任务退回 todo。"""
    long_task = client_with_seed.post(
        "/api/tasks",
        json={"title": "长期任务", "priority": 3, "estimate_min": 60},
    ).json()["data"]

    first = client_with_seed.post(
        "/api/plans/generate", json={"goal": "写需求文档", "horizon_days": 7}
    ).json()["data"]
    assert any(item["title"] == "长期任务" for item in first["items"]), first["items"]
    client_with_seed.post(f"/api/plans/{first['id']}/apply")

    old_reminders = client_with_seed.get("/api/reminders").json()["data"]
    old_pending_ids = {
        row["id"] for row in old_reminders if row["status"] == "pending"
    }
    assert old_pending_ids

    # 把长期任务推到规划窗口之外：下一版排不进去，但状态还是 planned
    far = (date.today() + timedelta(days=30)).isoformat() + "T00:00:00"
    assert (
        client_with_seed.patch(
            f"/api/tasks/{long_task['id']}", json={"earliest_start": far}
        ).status_code
        == 200
    )

    second = client_with_seed.post(
        "/api/plans/generate", json={"goal": "复习操作系统", "horizon_days": 7}
    ).json()["data"]
    assert all(item["title"] != "长期任务" for item in second["items"])
    client_with_seed.post(f"/api/plans/{second['id']}/apply")

    statuses = {
        row["id"]: row["status"]
        for row in client_with_seed.get("/api/reminders").json()["data"]
    }
    assert all(statuses.get(reminder_id) != "pending" for reminder_id in old_pending_ids)

    tasks = client_with_seed.get("/api/tasks").json()["data"]
    dropped = next(task for task in tasks if task["id"] == long_task["id"])
    assert dropped["status"] == "todo"


def test_knowledge_search_returns_source(client_with_seed: TestClient):
    from app.core.db import SessionLocal
    from seeds.demo_data import _knowledge, _split_chunks
    from app.models.knowledge import KnowledgeChunk

    with SessionLocal() as db:
        docs, _ = _knowledge()
        for doc in docs:
            db.add(doc)
        db.flush()
        for doc in docs:
            for seq, chunk in enumerate(_split_chunks(doc.content)):
                db.add(KnowledgeChunk(doc_id=doc.id, seq=seq, content=chunk, embedding=[]))
        db.commit()

    result = client_with_seed.get(
        "/api/knowledge/search", params={"q": "校车 通勤 天马湖"}
    ).json()["data"]
    assert result
    assert result[0]["source"]
