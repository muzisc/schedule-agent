"""固定事件与通勤的端到端回归。"""

from datetime import date, time, timedelta

import pytest

from app.models.bus import BusSchedule
from app.services.appointments import is_fixed, timing

GOAL = "明天中午15： 30我要去天目湖考试，你安排一下"
TOMORROW = date.today() + timedelta(days=1)


@pytest.fixture
def planner(client, auth_headers, db):
    client.headers.update(auth_headers)
    legs = [
        BusSchedule(
            route="考试专线",
            from_campus=origin,
            to_campus=target,
            depart_at=time(h, m),
            arrive_at=time(ah, am),
            weekday_mask="1234567",
        )
        for origin, target, h, m, ah, am in [
            ("将军路校区", "天目湖校区", 12, 15, 13, 35),
            ("将军路校区", "天目湖校区", 14, 0, 15, 20),
            ("天目湖校区", "将军路校区", 16, 5, 17, 25),
            ("天目湖校区", "将军路校区", 18, 25, 19, 45),
        ]
    ]
    db.add_all(legs)
    db.commit()
    yield client
    for leg in legs:
        db.delete(leg)
    db.commit()


def generate(client, goal):
    response = client.post(
        "/api/plans/generate", json={"goal": goal, "horizon_days": 3}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_exam_duration_clarification(planner):
    answer = generate(planner, GOAL)
    assert answer["answer_kind"] == "duration"
    assert "15:30" in answer["answer"] and "12:15" in answer["answer"]
    assert "16:05" not in answer["answer"]
    assert planner.get("/api/plans/draft").json()["data"] is None
    assert planner.get("/api/events").json()["data"] == []


def test_confirm_without_replacing_plan(planner):
    first = generate(planner, "后天下午五点去D3教学楼")
    assert planner.post(f"/api/plans/{first['id']}/apply").status_code == 200
    tasks = planner.get("/api/tasks").json()["data"]
    draft = generate(planner, GOAL + "，持续90分钟")
    trip, exam = draft["items"]
    assert trip["locked"] and exam["locked"]
    assert trip["start"].endswith("12:15") and trip["end"].endswith("13:35")
    assert exam["start"] == f"{TOMORROW}T15:30" and exam["end"].endswith("17:00")
    assert "18:25" in str(draft["warnings"])
    url = f"/api/plans/{draft['id']}/apply"
    for item in (trip, exam):
        assert planner.post(url, json={"item_ids": [item["id"]]}).status_code == 422
    assert planner.post(url).json()["data"]["reminders"] == 2
    assert planner.post(url).json()["data"]["reminders"] == 0
    assert planner.get("/api/tasks").json()["data"] == tasks
    assert planner.get("/api/plans/active").json()["data"]["id"] == first["id"]
    events = planner.get("/api/events").json()["data"]
    assert [e["type"] for e in events] == ["travel", "exam"]
    assert generate(planner, GOAL)["answer_kind"] == "blocked"


def test_too_early_for_bus(planner):
    result = generate(planner, "明天上午9点去天目湖考试，持续60分钟")
    assert result["answer_kind"] == "blocked" and "校车" in result["answer"]


def test_calendar_collision_and_expired_draft(planner):
    draft = generate(planner, "明天下午三点半开会，持续1小时")
    assert len(draft["items"]) == 1
    planner.post(
        "/api/events",
        json={
            "title": "实验",
            "start_at": f"{TOMORROW}T16:00",
            "end_at": f"{TOMORROW}T17:00",
        },
    )
    assert planner.post(f"/api/plans/{draft['id']}/apply").status_code == 409
    result = generate(planner, "明天15:30-16:30开会")
    assert result["answer_kind"] == "blocked" and "实验" in result["answer"]


@pytest.mark.parametrize(
    "goal",
    [
        "明天考试几点",
        "明天15:30之前写完会议纪要",
        "查询天目湖考试地点",
        "帮我复习考试重点",
        "取消明天会议",
    ],
)
def test_non_appointments(goal):
    assert not is_fixed(goal)


def test_parse_duration():
    start, end = timing("明天下午三点半面试，持续一个半小时", date.today())
    assert start.time() == time(15, 30) and end.time() == time(17)


def test_demo_friday_conflict_and_real_timetable(client, db, auth_headers):
    from app.core.security import decode_access_token
    from seeds.demo_data import _buses, _courses, _events

    uid = decode_access_token(auth_headers["Authorization"].split()[1])
    client.headers.update(auth_headers)
    buses = _buses()
    courses = _courses(uid)
    lab = _events(uid)[-1]
    friday = date.today() + timedelta(days=(4 - date.today().weekday()) % 7 or 7)
    lab.start_at = lab.start_at.replace(
        year=friday.year, month=friday.month, day=friday.day
    )
    lab.end_at = lab.end_at.replace(
        year=friday.year, month=friday.month, day=friday.day
    )
    db.add_all([*buses, *courses, lab])
    db.commit()
    goal = f"{friday} 15:30去天目湖考试，持续90分钟"
    try:

        def request():
            return client.post(
                "/api/plans/generate",
                json={
                    "goal": goal,
                    "horizon_days": 14,
                },
            ).json()["data"]

        blocked = request()
        assert blocked["answer_kind"] == "blocked"
        assert lab.title in blocked["answer"]
        db.delete(lab)
        db.commit()
        draft = request()
        assert [row["start"][11:] for row in draft["items"]] == ["12:15", "15:30"]
        assert draft["items"][0]["end"].endswith("13:35")
    finally:
        for bus in buses:
            db.delete(bus)
        db.commit()


def test_exam_query_and_local_meeting(planner):
    assert generate(planner, "明天考试几点")["kind"] == "answer"
    plan = generate(planner, "明天下午三点开会，持续60分钟")
    assert len(plan["items"]) == 1 and plan["items"][0]["start"].endswith("15:00")
    assert planner.post(f"/api/plans/{plan['id']}/apply").status_code == 200
    event = planner.get("/api/events").json()["data"][0]
    planner.delete(f"/api/events/{event['id']}")
    assert all(
        r["status"] != "pending" for r in planner.get("/api/reminders").json()["data"]
    )


def test_advance_notice_is_not_duration(planner):
    assert generate(planner, GOAL + "，提前30分钟到")["answer_kind"] == "duration"


def test_event_links_for_new_and_legacy_plans(planner, db):
    from app.models.plan import Plan

    plan = generate(planner, GOAL + "，持续90分钟")
    assert planner.post(f"/api/plans/{plan['id']}/apply").status_code == 200
    reminders = planner.get("/api/reminders").json()["data"]
    trip, exam = planner.get("/api/events").json()["data"]
    assert trip["created_at"] and exam["created_at"]
    assert trip["related_event_ids"] == [exam["id"]]
    assert exam["related_event_ids"] == [trip["id"]]
    assert trip["is_fixed"] and exam["is_fixed"]
    row = db.get(Plan, plan["id"])
    assert row.metrics["_event_ids"] == [trip["id"], exam["id"]]

    # 部分历史记录仅在提醒中保留关联关系，两条手动创建的同名日程不能混入。
    row.metrics = {k: v for k, v in row.metrics.items() if k != "_event_ids"}
    db.commit()
    for item in (trip, exam):
        created = planner.post("/api/events", json=item)
        assert created.status_code == 200
    rows = planner.get("/api/events").json()["data"]
    linked = {event["id"]: event["related_event_ids"] for event in rows}
    assert len(linked) == 4
    assert linked.pop(trip["id"]) == [exam["id"]]
    assert linked.pop(exam["id"]) == [trip["id"]]
    assert not any(linked.values())
    assert planner.get("/api/tasks").json()["data"] == []
    assert planner.get("/api/reminders").json()["data"] == reminders
    assert planner.delete(f"/api/events/{exam['id']}").status_code == 200
    assert all(not event["related_event_ids"] for event in planner.get("/api/events").json()["data"])
