"""BUG-09 至 BUG-12：账号隔离、草稿失效、更新参数、流式超时。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.agents.orchestrator import PlanOrchestrator
from app.api import plans
from app.core.db import SessionLocal
from app.core.security import decode_access_token
from app.models.reminder import Reminder
from app.services import reminder_service


@pytest.fixture
def api(client, auth_headers):
    client.headers.update(auth_headers)
    return client


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def user_id(api):
    return decode_access_token(api.headers["Authorization"].split()[1])


def reminder(uid, minutes):
    return Reminder(user_id=uid, title=str(minutes), dedupe_key=uuid4().hex,
                    fire_at=datetime.now() + timedelta(minutes=minutes))


@pytest.mark.parametrize("route", ["tick", "demo-fire"])
def test_manual_send_is_scoped(api, db, route):
    uid = user_id(api)
    other = data(api.post("/api/auth/register", json={
        "username": uuid4().hex[:12], "password": "123456",
    }))
    second = decode_access_token(other["access_token"])
    db.add_all([reminder(uid, -10), reminder(uid, -5), reminder(uid, 60), reminder(second, -20)])
    db.commit()
    result = data(api.post("/api/reminders/" + route))
    assert result["sent"] == (2 if route == "tick" else 1)
    assert db.scalar(select(Reminder.status).where(Reminder.user_id == second)) == "pending"
    rows = data(api.get("/api/reminders"))
    assert {r["title"] for r in rows if r["status"] == "sent"} == (
        {"-10", "-5"} if route == "tick" else {"-10"}
    )
    # 后台仍扫描所有账号，但不能重复送达。
    reminder_service.tick(db)
    assert db.scalar(select(Reminder.status).where(Reminder.user_id == second)) == "sent"
    assert data(api.post("/api/reminders/tick"))["sent"] == 0
    assert len(data(api.get("/api/notifications"))) == 2


def test_concurrent_scans(api, db):
    uid = user_id(api)
    db.add(reminder(uid, -2))
    db.commit()
    barrier = Barrier(2)

    def scan(_):
        with SessionLocal() as session:
            barrier.wait(5)
            return reminder_service.tick(session, user_id=uid)["sent"]

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(scan, range(2))) == [0, 1]


def test_demo_fires_only_one_future_reminder(api, db):
    uid = user_id(api)
    db.add_all([reminder(uid, 30), reminder(uid, 90)])
    db.commit()
    assert data(api.post("/api/reminders/tick"))["sent"] == 0
    assert data(api.post("/api/reminders/demo-fire"))["reminder"] == "30"
    assert [r["title"] for r in data(api.get("/api/notifications"))] == ["30"]
    assert data(api.post("/api/reminders/tick"))["has_pending"]


def preview(api, tid):
    return data(api.post("/api/plans/reschedule", json={
        "task_ids": [tid], "start": (date.today() + timedelta(days=1)).isoformat(),
        "horizon_days": 1,
    }))


@pytest.mark.parametrize("targeted", [True, False])
def test_deleted_and_recreated_task_invalidates_old_draft(api, targeted):
    body = {"title": "复习高数", "estimate_min": 60}
    task = data(api.post("/api/tasks", json=body))
    draft = preview(api, task["id"]) if targeted else data(api.post(
        "/api/plans/generate", json={"goal": "明天下午六点去D3教学楼"}
    ))
    assert any(i["task_id"] == task["id"] for i in draft["items"])
    data(api.delete(f"/api/tasks/{task['id']}"))
    data(api.post("/api/tasks", json=body))
    assert api.post(f"/api/plans/{draft['id']}/apply").status_code == 409
    assert data(api.get("/api/plans/draft")) is None
    assert data(api.get("/api/reminders")) == []
    assert len(data(api.get("/api/tasks"))) == 1


def test_unrelated_targeted_draft_survives_delete(api):
    keep = data(api.post("/api/tasks", json={"title": "保留"}))
    remove = data(api.post("/api/tasks", json={"title": "删除"}))
    draft = preview(api, keep["id"])
    data(api.delete(f"/api/tasks/{remove['id']}"))
    data(api.post(f"/api/plans/{draft['id']}/apply"))


@pytest.mark.parametrize("field", [
    "title", "note", "priority", "estimate_min", "campus", "tags", "status", "queued",
])
def test_reject_explicit_null(api, field):
    task = data(api.post("/api/tasks", json={"title": "任务"}))
    res = api.patch(f"/api/tasks/{task['id']}", json={"priority": 4, field: None})
    assert res.status_code == 422
    assert data(api.get("/api/tasks")) == [task]


def test_dates_can_be_cleared(api):
    task = data(api.post("/api/tasks", json={
        "title": "保留标题", "note": "保留备注", "deadline": "2099-02-01T10:00",
        "earliest_start": "2099-02-01T08:00",
    }))
    updated = data(api.patch(f"/api/tasks/{task['id']}", json={
        "deadline": None, "earliest_start": None,
    }))
    assert updated == {**task, "deadline": None, "earliest_start": None}


def test_blank_title(api):
    assert api.post("/api/tasks", json={"title": "  "}).status_code == 422
    task = data(api.post("/api/tasks", json={"title": "标题"}))
    assert api.patch(f"/api/tasks/{task['id']}", json={"title": "  "}).status_code == 422


@pytest.mark.parametrize("stalled", [False, True])
def test_stream_uses_idle_timeout(api, monkeypatch, stalled):
    previous = data(api.post("/api/plans/generate", json={"goal": "明天去图书馆"}))
    clock = [0]
    monkeypatch.setattr(plans, "monotonic", lambda: clock[0])
    original = PlanOrchestrator._execute

    def simulate(self, run, goal, started):
        for seq in range(3):
            clock[0] += 60
            self._progress("step_started", {"seq": seq})
        if stalled:
            clock[0] += 121
        return original(self, run, goal, started)

    monkeypatch.setattr(PlanOrchestrator, "_execute", simulate)
    result = api.post("/api/plans/generate/stream", json={"goal": "明天下午六点去D3教学楼"})
    if stalled:
        assert "event: error" in result.text and "超时" in result.text
        assert "event: done" not in result.text
        assert data(api.get("/api/plans/draft"))["id"] == previous["id"]
    else:
        assert "event: done" in result.text and "event: error" not in result.text
        draft = data(api.get("/api/plans/draft"))
        assert draft["items"] and draft["id"] != previous["id"]
