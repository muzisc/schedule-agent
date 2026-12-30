"""明确指定活动日期时，规划窗口从该日开始，原计划保持不变。"""

from datetime import date, datetime, timedelta

import pytest

from app.services.appointments import planning_start


@pytest.fixture
def friday(client, auth_headers, monkeypatch):
    from app.agents import cancellation, nodes
    from app.agents.llm import mock_provider
    from app.services import appointments, planning_service, reminder_service
    from app.services.planning_engine import engine

    class Friday(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 25)

    class Afternoon(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 15, 5, 26)

    monkeypatch.setattr(nodes, "date", Friday)
    monkeypatch.setattr(cancellation, "date", Friday)
    for module in (nodes, cancellation, engine, mock_provider, planning_service, appointments, reminder_service):
        monkeypatch.setattr(module, "datetime", Afternoon)
    client.headers.update(auth_headers)
    return client


def generate(client, text, days):
    response = client.post("/api/plans/generate", json={"goal": text, "horizon_days": days})
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize("days", [1, 3, 7])
def test_tomorrow_keeps_today_and_its_reminder(friday, days):
    old = generate(friday, "待会四点我要去体育馆", 1)
    assert friday.post(f"/api/plans/{old['id']}/apply").status_code == 200
    original, = friday.get("/api/reminders").json()["data"]
    plan = generate(friday, "明天下午三点我要去体育馆", days)
    assert plan["horizon_start"] == "2026-12-26"
    assert plan["horizon_end"] == (date(2026, 12, 26) + timedelta(days=days - 1)).isoformat()
    item, = plan["items"]
    assert item["start"] == "2026-12-26T15:00"
    assert plan["metrics"]["total_minutes"] == 60
    assert not plan["diff"]["removed"] and len(plan["diff"]["added"]) == 1
    url = f"/api/plans/{plan['id']}/apply"
    selection = {"item_ids": [item["id"]]}
    response = friday.post(url, json=selection)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["reminders"] == 1
    assert friday.post(url, json=selection).json()["data"]["reminders"] == 0
    active = friday.get("/api/plans/active").json()["data"]
    assert active["metrics"]["total_minutes"] == 120
    assert [i["start"] for i in active["items"]] == ["2026-12-25T16:00", "2026-12-26T15:00"]
    assert len({i["task_id"] for i in active["items"]}) == 2
    assert all(task["status"] == "planned" for task in friday.get("/api/tasks").json()["data"])
    rows = friday.get("/api/reminders").json()["data"]
    assert len(rows) == 2 and all(r["status"] == "pending" for r in rows)
    assert any(r["id"] == original["id"] and r["fire_at"] == original["fire_at"] for r in rows)


def test_tomorrow_fixed_meeting_and_partial_overlap(friday):
    meeting = generate(friday, "明天下午三点半开会，持续90分钟", 1)
    assert meeting["horizon_start"] == "2026-12-26"
    assert friday.post(f"/api/plans/{meeting['id']}/apply").status_code == 200
    plan = generate(friday, "明天下午三点我要去体育馆", 1)
    assert plan["items"][0]["start"] == "2026-12-26T17:00"
    assert "开会" in str(plan["warnings"])


def test_date_anchor_is_not_a_deadline():
    today = date(2026, 12, 25)
    assert planning_start("明天下午三点前完成作业", today) is None
    assert planning_start("后天前交报告", today) is None
    assert planning_start("今天写作业，明天复习", today) is None
    assert planning_start("写报告", today) is None
    assert planning_start("周六去图书馆", today) == date(2026, 12, 26)
    assert planning_start("后天去图书馆", today) == date(2026, 12, 27)


def test_no_silent_spill_to_day_after_tomorrow(friday):
    friday.post("/api/events", json={
        "title": "实验", "start_at": "2026-12-26T15:30", "end_at": "2026-12-26T23:59",
    })
    plan = generate(friday, "明天下午三点我要去体育馆", 3)
    assert not plan["items"]
    assert plan["metrics"]["unplaced_count"] == 1
    assert "实验" in str(plan["warnings"])


def test_same_day_active_slot_blocks_new_request(friday):
    first = generate(friday, "明天下午三点我要去体育馆", 1)
    assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    second = generate(friday, "明天下午三点半去图书馆", 1)
    assert len(second["items"]) == 1
    assert second["items"][0]["start"] >= "2026-12-26T16:00"
    assert "体育馆" in str(second["warnings"])


@pytest.mark.parametrize("status", ["todo", "planned"])
def test_same_gym_different_times_keep_both(friday, status):
    afternoon = generate(friday, "明天下午三点去体育馆", 1)
    applied = friday.post(f"/api/plans/{afternoon['id']}/apply").json()["data"]
    existing = applied["plan"]["items"][0]
    # 第 22 版草稿中，下午的活动仍在生效计划中，但对应任务状态为 todo。
    assert friday.patch(
        f"/api/tasks/{existing['task_id']}", json={"status": status}
    ).status_code == 200
    original, = friday.get("/api/reminders").json()["data"]

    morning = generate(friday, "明天上午10点去体育馆", 1)
    slot, = morning["items"]
    assert slot["title"] == "去体育馆"
    assert (slot["start"], slot["end"]) == ("2026-12-26T10:00", "2026-12-26T11:00")
    assert morning["metrics"]["conflict_count"] == 0
    result = friday.post(f"/api/plans/{morning['id']}/apply").json()["data"]
    assert result["created_tasks"] == result["reminders"] == 1
    items = result["plan"]["items"]
    assert [row["start"] for row in items] == ["2026-12-26T10:00", "2026-12-26T15:00"]
    assert items[1]["task_id"] == existing["task_id"] != items[0]["task_id"]
    reminders = friday.get("/api/reminders").json()["data"]
    assert len(reminders) == 2
    assert any(r["id"] == original["id"] and r["status"] == "pending" for r in reminders)

    again = generate(friday, "明天上午十点去体育馆", 1)
    assert again["answer_kind"] == "duplicate" and "10:00" in again["answer"]
    assert friday.get("/api/plans/draft").json()["data"] is None
    assert friday.get("/api/reminders").json()["data"] == reminders


def test_timed_visit_with_empty_model_extraction(friday, monkeypatch):
    from app.agents.llm.mock_provider import MockProvider

    monkeypatch.setattr(MockProvider, "_planner", lambda self, context: {"tasks": []})
    plan = generate(friday, "明天上午10点去体育馆", 1)
    item, = plan["items"]
    assert item["title"] == "去体育馆" and item["start"] == "2026-12-26T10:00"


def test_pending_same_name_at_different_hour(friday):
    pending = friday.post("/api/tasks", json={
        "title": "去体育馆", "earliest_start": "2026-12-26T15:00",
    }).json()["data"]
    plan = generate(friday, "明天上午10点去体育馆", 1)
    assert [(row["start"], row["task_id"]) for row in plan["items"]] == [
        ("2026-12-26T10:00", None), ("2026-12-26T15:00", pending["id"]),
    ]


def test_daily_work_limit_with_active_items(friday, monkeypatch):
    from app.agents.llm.mock_provider import MockProvider

    for goal in ["今天下午四点去体育馆", "明天上午八点去游泳馆", "明天上午十点去体育馆", "明天下午三点去体育馆"]:
        previous = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{previous['id']}/apply").status_code == 200
    before = friday.get("/api/plans/active").json()["data"]["items"]

    # 复现第 26 版：模型将一件工作拆成五件，仍必须只计算一次总量。
    def five_blocks(self, context):
        return {"tasks": [
            {"title": f"课设需求文档（第{i}块）", "estimate_min": 120,
             "deadline": "2026-12-30T22:00:00", "priority": 2}
            for i in range(1, 6)
        ]}

    monkeypatch.setattr(MockProvider, "_planner", five_blocks)
    plan = generate(friday, "下周三前把课设需求文档写完，每天最多两小时，大概10小时", 7)
    assert plan["metrics"]["work_limit_min"] == 120
    assert plan["metrics"]["total_minutes"] == 600
    task, = plan["metrics"]["extra_tasks"]
    assert task["title"] == "课设需求文档" and task["estimate_min"] == 600
    assert task["deadline"] == "2026-12-30T00:00:00"
    assert plan["metrics"]["per_day"] == {f"2026-12-{i}": 120 for i in range(25, 30)}
    assert not plan["metrics"]["unplaced"] and not plan["diff"]["removed"]
    assert all(i["title"] == "课设需求文档" for i in plan["items"])
    result = friday.post(f"/api/plans/{plan['id']}/apply")
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert data["created_tasks"] == 1
    final = data["plan"]["items"]
    assert {(i["task_id"], i["start"], i["end"]) for i in before} <= {
        (i["task_id"], i["start"], i["end"]) for i in final
    }


def test_daily_limit_mock_and_short_window(friday):
    plan = generate(friday, "下周三前把课设需求文档写完，每天最多两小时，大概10小时", 3)
    assert len(plan["metrics"]["extra_tasks"]) == 1
    assert plan["metrics"]["total_minutes"] == 360
    assert all(n == 120 for n in plan["metrics"]["per_day"].values())
    remaining, = plan["metrics"]["unplaced"]
    assert remaining["estimate_min"] == 240
    assert "240 分钟未排入" in plan["explanation"]


def test_exact_cancellation_preserves_other_times_and_reminders(friday):
    for goal in ["今天下午四点去体育馆", "明天上午八点去游泳馆", "明天上午十点去体育馆",
                 "明天下午三点去体育馆", "后天上午八点去游泳馆", "后天下午三点去游泳馆"]:
        plan = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{plan['id']}/apply").status_code == 200

    def active():
        items = friday.get("/api/plans/active").json()["data"]["items"]
        return [(i["task_id"], i["start"], i["end"]) for i in items]

    def reminders():
        return friday.get("/api/reminders").json()["data"]

    before, alerts = active(), reminders()
    assert len(before) == len(alerts) == 6
    target_id = before[0][0]
    assert before[0][1] == "2026-12-25T16:00"

    ambiguous = generate(friday, "明天不去体育馆了", 1)
    assert ambiguous["answer_kind"] == "clarify"
    assert "10:00" in ambiguous["answer"] and "15:00" in ambiguous["answer"]
    assert active() == before

    cancel = generate(friday, "今天下午四点我不去体育馆了，临时有事", 1)
    assert cancel["metrics"]["cancelled_task_ids"] == [target_id]
    assert cancel["items"] == [] and not cancel["metrics"]["unplaced"]
    assert len(cancel["diff"]["removed"]) == 1
    assert "16:00" in cancel["explanation"]
    assert active() == before and reminders() == alerts
    url = f"/api/plans/{cancel['id']}/apply"
    response = friday.post(url)
    assert response.status_code == 200, response.text
    assert active() == before[1:]
    assert friday.post(url).json()["data"]["reminders"] == 0
    assert len(reminders()) == 6
    assert [r for r in reminders() if r["status"] == "pending"] == alerts[:-1]
    assert reminders()[-1]["status"] == "cancelled"
    assert friday.get("/api/events").json()["data"] == []
    assert [r["id"] for r in friday.get("/api/tasks?status=cancelled").json()["data"]] == [target_id]


@pytest.mark.parametrize("goal", [
    "今天下午四点我不去体育馆了，我临时有个很重要的会议，",
    "下周三前把课设需求文档写完，每天最多两小时，大概10小时",
])
def test_legacy_draft_cannot_replace_active(friday, db, goal):
    from app.models.plan import Plan

    first = generate(friday, "今天下午四点去体育馆", 1)
    assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    old = generate(friday, "明天下午三点去图书馆", 1)
    row = db.get(Plan, old["id"])
    row.goal = goal
    row.metrics = {k: v for k, v in row.metrics.items() if k != "work_limit_min"}
    db.commit()

    assert friday.get("/api/plans/draft").json()["data"]["needs_regeneration"]
    assert friday.post(f"/api/plans/{old['id']}/apply").status_code == 409
    assert friday.get("/api/plans/active").json()["data"]["id"] == first["id"]


def test_replace_gym_with_meeting(friday):
    for goal in ["今天下午四点去体育馆", "明天上午十点去体育馆"]:
        first = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    before = friday.get("/api/plans/active").json()["data"]["items"]
    alerts = friday.get("/api/reminders").json()["data"]
    plan = generate(friday, "今天下午四点我不去体育馆了，我临时有个很重要的会议，", 1)
    assert plan["metrics"]["replacement"] and plan["metrics"]["fixed"]
    assert plan["metrics"]["cancelled_task_ids"] == [before[0]["task_id"]]
    item, = plan["items"]
    assert (item["title"], item["start"], item["end"]) == ("会议", "2026-12-25T16:00", "2026-12-25T17:00")
    assert "沿用" in str(plan["warnings"])
    assert friday.get("/api/plans/active").json()["data"]["items"] == before
    assert friday.get("/api/reminders").json()["data"] == alerts
    assert friday.get("/api/events").json()["data"] == []
    url = f"/api/plans/{plan['id']}/apply"
    assert friday.post(url, json={"item_ids": []}).status_code == 422
    response = friday.post(url, json={"item_ids": [item["id"]]})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["reminders"] == 1
    assert friday.post(url).json()["data"]["reminders"] == 0
    event, = friday.get("/api/events").json()["data"]
    assert event["title"] == "会议" and event["is_fixed"]
    kept, = friday.get("/api/plans/active").json()["data"]["items"]
    assert kept["task_id"] == before[1]["task_id"] and kept["start"] == before[1]["start"]
    reminders = friday.get("/api/reminders").json()["data"]
    assert len(reminders) == 3
    assert sum(r["status"] == "pending" for r in reminders) == 2
    assert any(r["status"] == "pending" and "会议" in r["title"] for r in reminders)
    assert alerts[0] in reminders
    assert friday.get("/api/tasks?status=cancelled").json()["data"][0]["id"] == before[0]["task_id"]


@pytest.mark.parametrize("after", [False, True])
def test_replace_with_another_task(friday, after):
    first = generate(friday, "今天下午四点去体育馆", 1)
    assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    if after:
        cancel = generate(friday, "今天下午四点不去体育馆了", 1)
        result = friday.post(f"/api/plans/{cancel['id']}/apply").json()["data"]
        assert result["plan"]["metrics"]["freed_slot"]["start"] == "2026-12-25T16:00"
        plan = generate(friday, "在刚取消的时段安排去图书馆，持续45分钟", 1)
    else:
        plan = generate(friday, "取消今天下午四点去体育馆，改成去图书馆，持续45分钟", 1)
    assert plan["metrics"]["replacement"], plan
    item, = plan["items"]
    assert (item["title"], item["start"], item["end"]) == ("去图书馆", "2026-12-25T16:00", "2026-12-25T16:45")
    url = f"/api/plans/{plan['id']}/apply"
    response = friday.post(url)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["created_tasks"] == 1
    assert friday.post(url).json()["data"]["created_tasks"] == 0
    final, = friday.get("/api/plans/active").json()["data"]["items"]
    assert final["title"] == "去图书馆"
    assert len(friday.get("/api/tasks?status=cancelled").json()["data"]) == 1


def test_replace_conflict_and_stale_draft(friday):
    for goal in ["今天下午四点去体育馆", "今天晚上六点去图书馆"]:
        first = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    before = friday.get("/api/plans/active").json()["data"]
    for activity in ["开会", "看书"]:
        block = generate(friday, f"把今天下午四点去体育馆改成{activity}，持续3小时", 1)
        assert block["answer_kind"] == "blocked", block
        assert "图书馆" in block["answer"]
    plan = generate(friday, "今天下午四点不去体育馆了，改成下午四点半开会，持续45分钟", 1)
    assert plan["items"][0]["start"] == "2026-12-25T16:30"
    assert plan["items"][0]["end"] == "2026-12-25T17:15"
    other = generate(friday, "今天下午四点半面试，持续30分钟", 1)
    assert other["answer_kind"] == "blocked"
    extra = generate(friday, "今天晚上八点面试，持续30分钟", 1)
    assert friday.post(f"/api/plans/{extra['id']}/apply").status_code == 200
    assert friday.post(f"/api/plans/{plan['id']}/apply").status_code == 409
    assert friday.get("/api/plans/active").json()["data"] == before
    assert friday.get("/api/tasks?status=cancelled").json()["data"] == []


def test_use_legacy_cancelled_slot_for_meeting(friday, db):
    from app.models.plan import Plan

    first = generate(friday, "明天下午四点去体育馆", 1)
    assert friday.post(f"/api/plans/{first['id']}/apply").status_code == 200
    cancel = generate(friday, "明天下午四点不去体育馆了", 1)
    assert friday.post(f"/api/plans/{cancel['id']}/apply").status_code == 200
    old = db.get(Plan, cancel["id"])
    old.metrics = {k: v for k, v in old.metrics.items() if k not in ("freed_slot", "replacement")}
    db.commit()
    active = friday.get("/api/plans/active").json()["data"]
    assert active["metrics"]["freed_slot"]["start"] == "2026-12-26T16:00"
    plan = friday.post("/api/plans/generate", json={
        "goal": "在刚取消的时段安排开会，16:00-17:30", "parent_plan_id": active["id"]
    }).json()["data"]
    assert plan["items"][0]["end"] == "2026-12-26T17:30", plan
    assert not plan["cancelled"]
    assert friday.post(f"/api/plans/{plan['id']}/apply").status_code == 200
    assert not friday.get("/api/plans/active").json()["data"]["metrics"].get("freed_slot")
    assert len(friday.get("/api/events").json()["data"]) == 1


def test_replace_calendar_meeting_with_basketball(friday):
    for goal in ["明天上午八点去游泳馆", "明天上午十点去体育馆", "明天下午三点有个重要的会议，持续60分钟"]:
        old = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{old['id']}/apply").status_code == 200
    before = friday.get("/api/plans/active").json()["data"]["items"]
    meeting, = friday.get("/api/events").json()["data"]
    alerts = friday.get("/api/reminders").json()["data"]
    plan = generate(friday, "明天下午3点我不去会议了，我打算去篮球馆", 1)
    assert plan["cancelled"] == ["会议"] and plan["metrics"]["replacement"]
    assert not plan["metrics"]["cancelled_task_ids"]
    assert [i["title"] for i in plan["diff"]["removed"]] == ["会议"]
    item, = plan["items"]
    assert (item["title"], item["start"], item["end"]) == ("去篮球馆", "2026-12-26T15:00", "2026-12-26T16:00")
    assert friday.get("/api/events").json()["data"] == [meeting]
    assert friday.get("/api/reminders").json()["data"] == alerts
    url = f"/api/plans/{plan['id']}/apply"
    response = friday.post(url, json={"item_ids": [item["id"]]})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["created_tasks"] == response.json()["data"]["reminders"] == 1
    assert friday.post(url).json()["data"]["reminders"] == 0
    assert friday.get("/api/events").json()["data"] == []
    after = friday.get("/api/plans/active").json()["data"]["items"]
    assert len(after) == 3 and after[-1]["title"] == "去篮球馆"
    assert [(i["task_id"], i["start"], i["end"]) for i in before] == [
        (i["task_id"], i["start"], i["end"]) for i in after[:-1]
    ]
    reminders = friday.get("/api/reminders").json()["data"]
    assert len(reminders) == 4
    assert all(r in reminders for r in alerts if "会议" not in r["title"])
    assert any("会议" in r["title"] and r["status"] == "cancelled" for r in reminders)
    assert any("去篮球馆" in r["title"] and r["status"] == "pending" for r in reminders)


def test_fixed_to_fixed_without_active_and_reuse(friday):
    old = generate(friday, "明天下午三点开会，持续90分钟", 1)
    assert friday.post(f"/api/plans/{old['id']}/apply").status_code == 200
    plan = generate(friday, "明天下午3点我不去会议了，改为面试", 1)
    assert plan["metrics"]["fixed"] and not plan["parent_plan_id"]
    assert friday.post(f"/api/plans/{plan['id']}/apply").status_code == 200
    event, = friday.get("/api/events").json()["data"]
    assert event["title"] == "面试" and "16:30" in event["end_at"]
    cancel = generate(friday, "取消明天下午三点的面试", 1)
    assert cancel["items"] == [] and cancel["cancelled"] == ["面试"]
    assert friday.post(f"/api/plans/{cancel['id']}/apply").status_code == 200
    assert friday.get("/api/events").json()["data"] == []
    reuse = generate(friday, "在刚取消的时段安排去篮球馆", 1)
    assert reuse["items"][0]["end"] == "2026-12-26T16:30"
    assert friday.post(f"/api/plans/{reuse['id']}/apply").status_code == 200


def test_event_replacement_conflict_ambiguity_and_stale(friday):
    for goal in ["明天下午三点开会，持续60分钟", "明天下午五点开会，持续30分钟"]:
        old = generate(friday, goal, 1)
        assert friday.post(f"/api/plans/{old['id']}/apply").status_code == 200
    events = friday.get("/api/events").json()["data"]
    assert generate(friday, "明天不去会议了，改成去篮球馆", 1)["answer_kind"] == "clarify"
    assert generate(friday, "明天下午3点不去会议了，改成打球，持续三小时", 1)["answer_kind"] == "blocked"
    assert friday.get("/api/events").json()["data"] == events
    plan = generate(friday, "明天下午3点我不去会议了，我打算去篮球馆", 1)
    change = {**events[0], "location": "教学楼三楼"}
    assert friday.put(f"/api/events/{events[0]['id']}", json=change).status_code == 200
    assert friday.post(f"/api/plans/{plan['id']}/apply").status_code == 409
    assert len(friday.get("/api/events").json()["data"]) == 2
    assert friday.get("/api/tasks").json()["data"] == []
    assert all(r["status"] == "pending" for r in friday.get("/api/reminders").json()["data"])
