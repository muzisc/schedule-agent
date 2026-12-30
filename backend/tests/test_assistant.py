"""助手问答：课程、班车、兜底话术。"""

from datetime import datetime, time

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.constants import CAMPUS_JIANGJUNLU, CAMPUS_MINGGUGONG
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.user import User
from app.services import qa_service


def _user(db: Session) -> User:
    user = User(username="qa_user", password_hash="x", nickname="问答")
    db.add(user)
    db.commit()
    return user


def test_answer_courses_and_buses(db: Session):
    user = _user(db)
    today = datetime.now().date()
    db.add(
        Course(
            user_id=user.id,
            name="问答测试课",
            weekday=today.weekday(),
            start_time=time(9, 0),
            end_time=time(10, 0),
            weeks="1-16",
        )
    )
    db.add(
        Course(
            user_id=user.id,
            name="下午测试课",
            weekday=today.weekday(),
            start_time=time(14, 0),
            end_time=time(15, 40),
            weeks="1-16",
        )
    )
    db.add(
        BusSchedule(
            route="将军路→明故宫",
            from_campus=CAMPUS_JIANGJUNLU,
            to_campus=CAMPUS_MINGGUGONG,
            depart_at=time(23, 30),
            arrive_at=time(23, 55),
            weekday_mask=str(today.weekday() + 1),
            note="测试班次",
        )
    )
    db.add(
        BusSchedule(
            route="明故宫→将军路",
            from_campus=CAMPUS_MINGGUGONG,
            to_campus=CAMPUS_JIANGJUNLU,
            depart_at=time(10, 0),
            arrive_at=time(10, 30),
            weekday_mask=str(today.weekday() + 1),
            note="明故宫测试班次",
        )
    )
    db.add(
        CalendarEvent(
            user_id=user.id,
            title="问答测试日程",
            start_at=datetime.combine(today, time(16, 0)),
            end_at=datetime.combine(today, time(17, 0)),
            campus=CAMPUS_JIANGJUNLU,
        )
    )
    db.commit()

    now = datetime.combine(today, time(8, 0))
    courses = qa_service.answer(db, user, "今天还有哪些课", now=now)
    assert courses["kind"] == "courses"
    assert "问答测试课" in courses["answer"]

    afternoon = qa_service.answer(db, user, "今天下午有什么课", now=now)
    assert "下午测试课" in afternoon["answer"]
    assert "问答测试课" not in afternoon["answer"]

    end_time = qa_service.answer(db, user, "今天几点下课", now=now)
    assert "15:40" in end_time["answer"]

    buses = qa_service.answer(db, user, "今天还有哪些班车", now=now)
    assert buses["kind"] == "buses"
    assert "23:30" in buses["answer"]

    from_ming = qa_service.answer(db, user, "明故宫还有哪些班车", now=now)
    assert "从明故宫校区出发" in from_ming["answer"]
    assert "10:00" in from_ming["answer"]

    schedule = qa_service.answer(db, user, "今天还有什么安排", now=now)
    assert schedule["kind"] == "schedule"
    assert "问答测试日程" in schedule["answer"]

    next_bus = qa_service.answer(db, user, "下一班校车", now=now)
    assert next_bus["kind"] == "buses"
    assert "下一班" in next_bus["answer"]


def test_answer_api_chat_and_unknown(client: TestClient, auth_headers: dict):
    chat = client.post(
        "/api/assistant/ask",
        json={"question": "你好"},
        headers=auth_headers,
    )
    assert chat.status_code == 200, chat.text
    assert chat.json()["data"]["kind"] == "chat"

    unknown = client.post(
        "/api/assistant/ask",
        json={"question": "帮我写一篇论文"},
        headers=auth_headers,
    )
    assert unknown.status_code == 200
    assert unknown.json()["data"]["kind"] == "unknown"
