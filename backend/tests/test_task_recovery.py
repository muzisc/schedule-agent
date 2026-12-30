"""未完成任务的定向重排、分段进度和恢复。"""

from datetime import date, datetime, time, timedelta

import pytest

from app.models.plan import Plan
from app.models.task import Task


@pytest.fixture
def api(client, auth_headers):
    client.headers.update(auth_headers)
    return client


def post(api, path, **body):
    response = api.post("/api/" + path, json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def get(api, path):
    return api.get("/api/" + path).json()["data"]


def tomorrow(n=1):
    return (date.today() + timedelta(days=n)).isoformat()


def preview(api, ids, offset=1, days=1):
    return post(
        api, "plans/reschedule", task_ids=ids, start=tomorrow(offset), horizon_days=days
    )


def apply(api, draft):
    return post(api, f"plans/{draft['id']}/apply")


def patch(api, task, **changes):
    response = api.patch(f"/api/tasks/{task['id']}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize("action", ["last_slot", "whole", "cancel"])
def test_partial_progress_and_reopen(api, db, action):
    task = post(api, "tasks", title="120分钟测试", estimate_min=120)
    tid = task["id"]
    first, _ = apply(api, preview(api, [tid]))["plan"]["items"]
    half = post(api, f"tasks/{tid}/slots/{first['id']}/complete")
    assert (half["completed_min"], half["remaining_min"]) == (60, 60)

    if action == "cancel":
        patch(api, task, status="cancelled")
        restored = patch(api, task, status="todo")
        assert (restored["completed_min"], restored["remaining_min"]) == (60, 60)
        return

    if action == "last_slot":
        last, = get(api, "plans/active")["items"]
        path = f"tasks/{tid}/slots/{last['id']}/complete"
        done = post(api, path)
        assert api.post("/api/" + path).status_code == 409
    else:
        done = patch(api, task, status="done")
    assert (done["status"], done["completed_min"], done["remaining_min"]) == ("done", 120, 0)
    assert db.get(Task, tid).progress.completed_min == 120
    assert patch(api, task, note="完成后备注")["completed_min"] == 120
    reopened = patch(api, task, status="todo")
    assert (reopened["completed_min"], reopened["remaining_min"]) == (0, 120)
    db.expire_all()
    assert db.get(Task, tid).progress.completed_min == 0
    assert preview(api, [tid])["metrics"]["total_minutes"] == 120


def test_legacy_done_reopens_with_full_duration(api, db):
    task = post(api, "tasks", title="历史已完成任务", estimate_min=120)
    row = db.get(Task, task["id"])
    row.ensure_progress().completed_min = 60
    row.status = "done"
    db.commit()
    assert get(api, "tasks")[0]["completed_min"] == 120
    assert patch(api, task, status="todo")["remaining_min"] == 120


def test_move_only_remaining_and_keep_other_reminders(api):
    due = tomorrow(6) + "T21:00:00"
    report = post(api, "tasks", title="完成报告", estimate_min=120, deadline=due)
    other = post(api, "tasks", title="取快递", estimate_min=15)
    ids = [report["id"], other["id"]]
    first = apply(api, preview(api, ids))["plan"]
    part = next(i for i in first["items"] if i["task_id"] == report["id"])
    path = f"tasks/{report['id']}/slots/{part['id']}/complete"
    progress = post(api, path)
    assert progress["remaining_min"] == progress["completed_min"] == 60
    assert api.post("/api/" + path).status_code == 409
    assert patch(api, report, queued=True)["queued"]
    before = get(api, "plans/active")
    reminders = get(api, "reminders")
    draft = preview(api, [report["id"]], 3)
    (row,) = draft["items"]
    assert (
        row["start"].startswith(tomorrow(3)) and draft["metrics"]["total_minutes"] == 60
    )
    assert get(api, "plans/active") == before and get(api, "reminders") == reminders
    applied = apply(api, draft)
    assert applied["created_tasks"] == 0 and applied["reminders"] == 1
    assert apply(api, draft)["reminders"] == 0
    active = get(api, "plans/active")
    assert len(active["items"]) == 2
    kept, moved = active["items"]
    assert kept["title"] == "取快递" and moved["task_id"] == report["id"]
    rpt = next(t for t in get(api, "tasks") if t["id"] == report["id"])
    assert rpt["deadline"] == due and not rpt["queued"] and rpt["remaining_min"] == 60
    assert rpt["earliest_start"].startswith(tomorrow(3))
    alerts = get(api, "reminders")
    assert all(r in alerts for r in reminders if "取快递" in r["title"])
    assert sum(r["status"] == "pending" for r in alerts) == 2
    assert sum(r["status"] == "cancelled" for r in alerts) == 2


def test_cancel_restore_finish(api):
    task = post(api, "tasks", title="整理笔记")
    apply(api, preview(api, [task["id"]]))
    patch(api, task, queued=True)
    cancelled = patch(api, task, status="cancelled")
    assert not cancelled["queued"]
    assert not get(api, "plans/active")["items"]
    assert get(api, "reminders")[0]["status"] == "cancelled"
    resp = api.post("/api/plans/reschedule", json={"task_ids": [task["id"]]})
    assert resp.status_code == 409
    assert patch(api, task, status="todo")["status"] == "todo"
    assert not get(api, "plans/active")["items"]
    post(
        api,
        "events",
        title="会议",
        start_at=tomorrow() + "T07:00",
        end_at=tomorrow() + "T11:00",
    )
    draft = preview(api, [task["id"]])
    assert draft["items"][0]["start"] >= tomorrow() + "T11:00"
    apply(api, draft)
    assert patch(api, task, status="done")["remaining_min"] == 0
    assert not get(api, "plans/active")["items"]
    assert all(r["status"] == "cancelled" for r in get(api, "reminders"))
    assert patch(api, task, status="todo")["remaining_min"] == 60


def test_dashboard_unfinished_and_deadline_guard(api, db):
    task = post(api, "tasks", title="上次未完成")
    done = post(api, "tasks", title="已完成", deadline=tomorrow(-1) + "T15:00")
    patch(api, done, status="done")
    expired = post(api, "tasks", title="过期作业", deadline=tomorrow(-1) + "T14:30")
    post(
        api,
        "events",
        title="过去的会议",
        start_at=tomorrow(-1) + "T13:00",
        end_at=tomorrow(-1) + "T14:00",
    )
    active = apply(api, preview(api, [task["id"]]))["plan"]
    slot = db.get(Plan, active["id"]).items[0]
    slot.start_at = datetime.combine(date.today() - timedelta(days=1), time(9))
    slot.end_at = slot.start_at + timedelta(hours=1)
    db.commit()
    reminder = get(api, "dashboard")["unfinished"]
    assert {r["id"] for r in reminder} == {task["id"], expired["id"]}
    assert next(r for r in reminder if not r["expired"])["missed_min"] == 60
    bad = api.post(
        "/api/plans/reschedule",
        json={"task_ids": [task["id"], expired["id"]], "start": tomorrow()},
    )
    assert bad.status_code == 409 and "截止时间" in bad.json()["message"]
    assert get(api, "plans/active")["id"] == active["id"]
    apply(api, preview(api, [task["id"]]))
    assert [r["id"] for r in get(api, "dashboard")["unfinished"]] == [expired["id"]]


def test_reschedule_bounds_and_stale(api):
    task = post(api, "tasks", title="分段写作", estimate_min=180)
    args = {"task_ids": [task["id"]], "start": tomorrow(-1), "horizon_days": 1}
    assert api.post("/api/plans/reschedule", json=args).status_code == 422
    post(
        api,
        "events",
        title="全天培训",
        start_at=tomorrow() + "T00:00",
        end_at=tomorrow(2) + "T00:00",
    )
    args["start"] = tomorrow()
    assert api.post("/api/plans/reschedule", json=args).status_code == 409
    assert get(api, "plans/draft") is None
    draft = preview(api, [task["id"]], 2)
    url = f"/api/plans/{draft['id']}/apply"
    assert (
        api.post(url, json={"item_ids": [draft["items"][0]["id"]]}).status_code == 422
    )
    patch(api, task, estimate_min=90)
    assert api.post(url).status_code == 409
    assert not get(api, "reminders")
    assert get(api, "plans/active") is None


def test_other_users_tasks_cannot_be_moved(api, db):
    import uuid

    from app.core.security import decode_access_token

    auth = post(
        api, "auth/register", username="sep_" + uuid.uuid4().hex[:7], password="123456"
    )
    other = Task(
        user_id=decode_access_token(auth["access_token"]), title="其他人的任务"
    )
    db.add(other)
    db.commit()
    resp = api.post("/api/plans/reschedule", json={"task_ids": [other.id]})
    assert resp.status_code == 404
    assert api.post(f"/api/tasks/{other.id}/slots/1/complete").status_code == 404


def test_daily_cap_applies_only_to_its_own_task(api, db):
    doc = post(api, "tasks", title="课设文档", estimate_min=240)
    second = post(api, "tasks", title="小组讨论", estimate_min=30)
    task = db.get(Task, doc["id"])
    task.ensure_progress().daily_limit_min = 120
    db.commit()
    draft = preview(api, [doc["id"], second["id"]], 1, 2)
    assert draft["metrics"]["total_minutes"] == 270
    assert sorted(draft["metrics"]["per_day"].values()) == [120, 150]
    assert apply(api, draft)["created_tasks"] == 0
