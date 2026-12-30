"""指定时间（“明天下午五点去…”）的解析与冲突提醒。"""

from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.agents.llm.mock_provider import _extract_deadline, _extract_earliest


def test_mock_router_polite_plan_question_is_plan_not_query():
    """「能帮我安排一下吗」是排程请求，不能因为以「吗」结尾就被当成查询。"""
    from app.agents.llm.mock_provider import MockProvider

    router = MockProvider()
    assert router._router({"goal": "能帮我安排一下吗"})["intent"] == "plan"
    assert router._router({"goal": "今天还有哪些课吗"})["intent"] == "query"


def test_mock_distinguishes_start_and_deadline():
    now = datetime(2026, 11, 16, 10, 0)

    assert _extract_earliest("明天下午五点去D3教学楼", now) == datetime(2026, 11, 17, 17, 0)
    assert _extract_earliest("明天下午五点前完成", now) is None
    assert _extract_deadline("明天下午五点前完成", now) == datetime(2026, 11, 17, 17, 0)


def test_requested_start_shifts_out_of_class_and_warns(
    client: TestClient, auth_headers: dict
):
    tomorrow = date.today() + timedelta(days=1)
    course = client.post(
        "/api/courses",
        json={
            "name": "数据结构实验",
            "weekday": tomorrow.weekday(),
            "start_time": "16:15:00",
            "end_time": "18:00:00",
            "campus": "将军路校区",
        },
        headers=auth_headers,
    )
    assert course.status_code == 200, course.text

    plan = client.post(
        "/api/plans/generate",
        json={"goal": "明天下午五点去D3教学楼", "horizon_days": 7},
        headers=auth_headers,
    ).json()["data"]

    items = [item for item in plan["items"] if "D3" in item["title"]]
    assert items, plan["items"]
    item = items[0]
    assert item["start"][:10] == tomorrow.isoformat()
    assert item["start"][11:16] == "18:00"

    warnings = " ".join(plan["warnings"])
    assert "数据结构实验" in warnings
    assert "18:00" in warnings
    assert "可选" in warnings


def test_relative_four_oclock_uses_next_occurrence():
    from app.agents.llm.mock_provider import _clean_title

    now = datetime(2026, 12, 25, 14, 43)
    goal = "待会四点我要去体育馆"
    assert _extract_earliest(goal, now) == now.replace(hour=16, minute=0)
    assert _clean_title(goal) == "去体育馆"
    assert _extract_earliest("等会儿四点半去图书馆", now) == now.replace(hour=16, minute=30)
    assert _extract_earliest("明天上午四点出发", now) == datetime(2026, 12, 26, 4)


def test_other_campus_does_not_require_a_shuttle_but_named_campus_does():
    from app.services.planning_engine import EngineContext, Preferences, TaskSpec, generate

    now = datetime(2026, 12, 25, 14, 43)
    start = now.replace(hour=16, minute=0)
    context = EngineContext(
        horizon_start=now.date(), horizon_days=1, now=now,
        prefs=Preferences(home_campus="将军路校区"),
        tasks=[TaskSpec(None, "去体育馆", campus="其他", earliest_start=start)],
    )
    result = generate(context)
    assert not result.unplaced and not result.conflicts and not result.notes
    assert [(item.start, item.end) for item in result.items] == [(start, start + timedelta(hours=1))]
    assert "在其他完成" not in result.items[0].reason

    context.tasks = [TaskSpec(None, "去明故宫体育馆", campus="明故宫校区", earliest_start=start)]
    result = generate(context)
    assert result.unplaced == context.tasks and not result.items
    assert "校车" in result.conflicts[0].message
    assert "本周" not in result.conflicts[0].message


def test_friday_gym_plan_ignores_wednesday_memory(client, auth_headers, monkeypatch):
    from app.agents import nodes
    from app.agents.llm import mock_provider
    from app.services import planning_service
    from app.services.planning_engine import engine

    class Friday(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 25)

    class Afternoon(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 14, 43, 2)

    monkeypatch.setattr(nodes, "date", Friday)
    for module in (nodes, engine, mock_provider, planning_service):
        monkeypatch.setattr(module, "datetime", Afternoon)
    original = mock_provider.MockProvider._planner

    def planner(self, context):
        output = original(self, context)
        output["tasks"][0]["campus"] = "其他"  # 复现真实模型返回的占位值
        return output

    monkeypatch.setattr(mock_provider.MockProvider, "_planner", planner)
    memory = client.post(
        "/api/memories", headers=auth_headers,
        json={"content": "周三下午通常要去明故宫校区开会"},
    )
    assert memory.status_code == 200
    response = client.post(
        "/api/plans/generate", headers=auth_headers,
        json={"goal": "待会四点我要去体育馆", "horizon_days": 1},
    )
    assert response.status_code == 200, response.text
    plan = response.json()["data"]
    item, = plan["items"]
    assert item["title"] == "去体育馆" and not item["campus"]
    assert item["start"] == "2026-12-25T16:00"
    assert item["end"] == "2026-12-25T17:00"
    assert "周五" in plan["explanation"] and "本周" not in plan["explanation"]
    assert not plan["warnings"] and not plan["citations"] and not plan["metrics"]["unplaced"]
    memories = client.get("/api/memories", headers=auth_headers).json()["data"]
    assert memories[0]["hit_count"] == 0
    applied = client.post(f"/api/plans/{plan['id']}/apply", headers=auth_headers)
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["created_tasks"] == 1


def test_gym_campus_must_come_from_the_request():
    from app.agents.nodes import _task_campus

    assert _task_campus("待会去体育馆", "去体育馆", "明故宫校区", single=True) == ""
    assert _task_campus("待会去明故宫体育馆", "去体育馆", "其他", single=True) == "明故宫校区"
    assert _task_campus("查询去明故宫的班车", "查询班车", "明故宫校区", single=True) == ""


def test_memory_weekday_scope():
    from app.services.memory_service import _applies_on

    assert not _applies_on("周三下午通常要去明故宫校区开会", {4})
    assert _applies_on("周三下午通常要去明故宫校区开会", {1, 2})
    assert _applies_on("周一、三、五去体育馆", {4})
    assert _applies_on("周一至周五去体育馆", {4})
    assert not _applies_on("周一至周五去体育馆", {5, 6})
    assert _applies_on("晚饭后散步", {4})
