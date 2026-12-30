"""跨接口回归测试，复用临时 SQLite 和 mock 模型。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from sqlalchemy import select

from app.agents.orchestrator import PlanOrchestrator
from app.api import plans
from app.core.errors import AppError
from app.core.security import decode_access_token
from app.models.agent import AgentRun
from app.models.plan import Plan
from app.models.user import User


@pytest.fixture
def planner(client, auth_headers):
    client.headers.update(auth_headers)
    return client


def generate(client):
    response = client.post("/api/plans/generate", json={"goal": "明天下午六点去D3教学楼"})
    assert response.status_code == 200, response.text
    draft = response.json()["data"]
    assert draft["items"]
    return draft


def test_partial_apply_and_retry(planner):
    planner.post("/api/tasks", json={"title": "做作业", "estimate_min": 60})
    draft = generate(planner)
    assert len(draft["items"]) >= 2
    item = next(row for row in draft["items"] if row["title"] == "做作业")
    url = f"/api/plans/{draft['id']}/apply"
    body = {"item_ids": [item["id"]]}
    response = planner.post(url, json=body)
    assert response.status_code == 200, response.text
    plan = response.json()["data"]["plan"]
    assert plan["metrics"]["item_count"] == len(plan["items"]) == 1
    assert plan["metrics"]["total_minutes"] == 60
    assert plan["metrics"]["per_day"] == {item["start"][:10]: 60}
    assert plan["metrics"]["conflict_count"] == 0
    assert planner.get("/api/plans/active").json()["data"]["metrics"] == plan["metrics"]
    assert planner.post(url, json=body).json()["data"]["reminders"] == 0
    assert len(planner.get("/api/reminders").json()["data"]) == 1


@pytest.mark.parametrize("change", ["delete", "event", "done"])
def test_stale_draft(planner, change):
    task = planner.post("/api/tasks", json={"title": "做作业"}).json()["data"]
    draft = generate(planner)
    item = draft["items"][0]
    url = f"/api/tasks/{task['id']}"
    if change == "delete":
        planner.delete(url)
    elif change == "done":
        planner.patch(url, json={"status": "done"})
    else:
        planner.post("/api/events", json={
            "title": "临时会议", "start_at": item["start"], "end_at": item["end"],
        })
    response = planner.post(f"/api/plans/{draft['id']}/apply")
    assert response.status_code == 409, response.text
    assert planner.get("/api/plans/active").json()["data"] is None
    assert planner.get("/api/reminders").json()["data"] == []
    if change == "delete":
        assert planner.get("/api/tasks").json()["data"] == []


def test_concurrent_apply(planner):
    drafts = [generate(planner), generate(planner)]
    assert drafts[0]["version"] != drafts[1]["version"]
    barrier = Barrier(2)

    def apply(draft):
        barrier.wait(timeout=5)
        return planner.post(f"/api/plans/{draft['id']}/apply").status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(apply, drafts)) == [200, 409]
    rows = planner.get("/api/plans").json()["data"]
    assert sum(row["status"] == "active" for row in rows) == 1


@pytest.mark.parametrize("cancel", [True, False])
def test_failure_after_persist_rolls_back(db, auth_headers, cancel):
    user_id = decode_access_token(auth_headers["Authorization"].split()[1])
    stopped = Event()

    def emit(event, data):
        if event == "step_finished" and data["agent"] == "persist":
            if not cancel:
                raise RuntimeError("模拟持久化后异常")
            stopped.set()

    runner = PlanOrchestrator(db, db.get(User, user_id), emit=emit, cancelled=stopped.is_set)
    with pytest.raises(AppError) as error:
        runner.run("明天下午六点去D3教学楼")
    assert error.value.http_status == (409 if cancel else 500)
    assert db.scalar(select(Plan).where(Plan.user_id == user_id)) is None
    run = db.scalar(select(AgentRun).where(AgentRun.user_id == user_id))
    assert run.status == "failed" and run.plan_id is None
    assert ("取消" if cancel else "模拟持久化") in run.error


def test_stream_timeout(planner, monkeypatch):
    monkeypatch.setattr(plans, "STREAM_TIMEOUT", 0)
    response = planner.post("/api/plans/generate/stream", json={"goal": "写需求分析"})
    assert "event: error" in response.text and "超时" in response.text
    assert "event: done" not in response.text


def test_busy_rejects_both_routes(planner, auth_headers):
    uid = decode_access_token(auth_headers["Authorization"].split()[1])
    plans._admit(uid)
    try:
        for suffix in ("", "/stream"):
            response = planner.post("/api/plans/generate" + suffix, json={"goal": "写报告"})
            assert response.status_code == 429
    finally:
        plans._release(uid)


def test_version_upgrade_is_repeatable():
    from sqlalchemy import create_engine, inspect
    from scripts.init_db import ensure_plan_version_index

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE plans (user_id INTEGER, version INTEGER)")
    ensure_plan_version_index(engine)
    ensure_plan_version_index(engine)
    assert inspect(engine).get_indexes("plans")[0]["unique"]


def test_unresolved_conflict_rejected(planner, monkeypatch):
    from app.agents import nodes
    from app.services.planning_engine.types import Conflict

    conflict = Conflict(kind="overlap", message="测试重叠")
    monkeypatch.setattr(nodes, "check", lambda *args: [conflict])
    monkeypatch.setattr(nodes, "fix", lambda ctx, prepared, result: result)
    response = planner.post("/api/plans/generate", json={"goal": "明天下午六点去D3教学楼"})
    assert response.status_code == 409
    assert "测试重叠" in response.json()["message"]
    assert planner.get("/api/plans/draft").json()["data"] is None


def test_stream_close_notifies_worker(db, auth_headers, monkeypatch):
    import asyncio

    uid = decode_access_token(auth_headers["Authorization"].split()[1])
    noticed = Event()

    def run(self, goal):
        import time

        self.emit("run_started", {})
        until = time.monotonic() + 3
        while time.monotonic() < until:
            if self.cancelled():
                noticed.set()
                return
            time.sleep(0.01)

    monkeypatch.setattr(PlanOrchestrator, "run", run)
    response = plans.generate_stream(plans.GenerateIn(goal="写作业"), db.get(User, uid), db)

    async def disconnect():
        stream = response.body_iterator
        assert "run_started" in await asyncio.wait_for(anext(stream), 2)
        await stream.aclose()

    asyncio.run(disconnect())
    assert noticed.wait(2)
