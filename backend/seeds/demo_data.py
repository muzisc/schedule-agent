"""演示数据："大三学生小航"的课表、校车、日程、待办、知识库和记忆。

为什么要这么全：
1. 前端第一次打开就有东西看；
2. 排程算法要有真实约束（跨校区、固定课、截止日期）才演得出效果；
3. 换台电脑答辩，一条命令恢复成同一个状态。

日期都相对"今天"生成，所以不管哪天运行，看到的都是这一周。
"""

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import (
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
    CAMPUS_OTHER,
    CAMPUS_TIANMUHU,
    TASK_TODO,
)
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.knowledge import KnowledgeChunk, KnowledgeDoc, Memory
from app.models.task import Task
from app.models.user import User, UserPreference
from app.services.knowledge_service import split_chunks as _split_chunks
from seeds.bus_timetable import (
    INNOVATION_TRIPS,
    SHORT_TRIP_MIN,
    TIANMU_DURATION_MIN,
    TIANMU_MASK,
    TIANMU_WEEKDAY_OUTBOUND,
    TIANMU_WEEKDAY_RETURN,
    TIANMU_WEEKEND_MASK,
    TIANMU_WEEKEND_OUTBOUND,
    TIANMU_WEEKEND_RETURN,
    TRANSIT_MORE_URL,
    WEEKDAY_MASK,
    WEEKEND_JIANG_TO_MING,
    WEEKEND_MASK,
    WEEKEND_MING_TO_JIANG,
    WORKDAY_JIANG_TO_MING,
    WORKDAY_MING_TO_JIANG,
)

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "123456"


def _next_weekday(target: int) -> datetime:
    """返回从今天算起、下一个"星期几"的零点（target: 0=周一）。"""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    delta = (target - today.weekday()) % 7
    return today + timedelta(days=delta)


def _courses(user_id: int) -> list[Course]:
    """一周 7 门课。周三 16:00 有大学英语，跨校区活动还要检查返程冲突。"""
    raw = [
        ("软件工程", "张静宣", "1 号楼 302", CAMPUS_JIANGJUNLU, 0, time(8, 0), time(9, 40), "#409eff"),
        ("数据库原理", "李老师", "2 号楼 105", CAMPUS_JIANGJUNLU, 0, time(14, 0), time(15, 40), "#67c23a"),
        ("计算机网络", "王老师", "3 号楼 201", CAMPUS_JIANGJUNLU, 1, time(10, 0), time(11, 40), "#e6a23c"),
        ("操作系统", "赵老师", "1 号楼 401", CAMPUS_JIANGJUNLU, 2, time(8, 0), time(9, 40), "#f56c6c"),
        ("大学英语", "Smith", "外语楼 203", CAMPUS_JIANGJUNLU, 2, time(16, 0), time(17, 40), "#909399"),
        ("软件工程实验", "张静宣", "实验楼 A301", CAMPUS_JIANGJUNLU, 3, time(14, 0), time(15, 40), "#409eff"),
        ("形势与政策", "刘老师", "4 号楼 101", CAMPUS_JIANGJUNLU, 4, time(8, 0), time(9, 40), "#67c23a"),
    ]
    return [
        Course(
            user_id=user_id,
            name=name,
            teacher=teacher,
            location=loc,
            campus=campus,
            weekday=weekday,
            start_time=start,
            end_time=end,
            weeks="1-16",
            color=color,
        )
        for name, teacher, loc, campus, weekday, start, end, color in raw
    ]


def _hm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _add_short_trip(
    rows: list[BusSchedule],
    *,
    route: str,
    origin: str,
    target: str,
    depart_text: str,
    stops: str,
    vehicles: int,
    mask: str,
    note: str,
) -> None:
    depart = _hm(depart_text)
    arrive_min = depart.hour * 60 + depart.minute + SHORT_TRIP_MIN
    rows.append(
        BusSchedule(
            route=route,
            from_campus=origin,
            to_campus=target,
            depart_at=depart,
            arrive_at=time((arrive_min // 60) % 24, arrive_min % 60),
            weekday_mask=mask,
            note=f"{stops}；{vehicles} 辆；{note}",
        )
    )


def _buses() -> list[BusSchedule]:
    """2026-11-02 起执行的校车时刻。

    明故宫 ↔ 将军路来自《南航班车时刻表整合表.xlsx》；
    周末表单独一份；创新港班车只在工作日运行。
    天目湖班次来自补充的 2026 秋季学期时刻表，按工作日和周末分开导入。
    """
    rows: list[BusSchedule] = []

    for depart_text, stops, vehicles in WORKDAY_MING_TO_JIANG:
        _add_short_trip(
            rows,
            route="明故宫→将军路",
            origin=CAMPUS_MINGGUGONG,
            target=CAMPUS_JIANGJUNLU,
            depart_text=depart_text,
            stops=stops,
            vehicles=vehicles,
            mask=WEEKDAY_MASK,
            note="2026-11-02 起执行；票价 4 元；约 30 分钟",
        )
    for depart_text, stops, vehicles in WORKDAY_JIANG_TO_MING:
        _add_short_trip(
            rows,
            route="将军路→明故宫",
            origin=CAMPUS_JIANGJUNLU,
            target=CAMPUS_MINGGUGONG,
            depart_text=depart_text,
            stops=stops,
            vehicles=vehicles,
            mask=WEEKDAY_MASK,
            note="2026-11-02 起执行；票价 4 元；约 30 分钟",
        )

    for depart_text, stops in WEEKEND_MING_TO_JIANG:
        _add_short_trip(
            rows,
            route="周末·明故宫→将军路",
            origin=CAMPUS_MINGGUGONG,
            target=CAMPUS_JIANGJUNLU,
            depart_text=depart_text,
            stops=stops,
            vehicles=1,
            mask=WEEKEND_MASK,
            note="周末及节假日运行；票价 4 元；约 30 分钟",
        )
    for depart_text, stops in WEEKEND_JIANG_TO_MING:
        _add_short_trip(
            rows,
            route="周末·将军路→明故宫",
            origin=CAMPUS_JIANGJUNLU,
            target=CAMPUS_MINGGUGONG,
            depart_text=depart_text,
            stops=stops,
            vehicles=1,
            mask=WEEKEND_MASK,
            note="周末及节假日运行；票价 4 元；约 30 分钟",
        )

    for origin, target, depart_text, arrive_text, stops, vehicles in INNOVATION_TRIPS:
        rows.append(
            BusSchedule(
                route="创新港通勤",
                from_campus=origin,
                to_campus=target,
                depart_at=_hm(depart_text),
                arrive_at=_hm(arrive_text),
                weekday_mask=WEEKDAY_MASK,
                note=f"{stops}；{vehicles} 辆；工作日运行，周末及节假日停发",
            )
        )

    def add_tianmu(
        origin: str,
        target: str,
        depart_text: str,
        stops: str,
        mask: str,
    ) -> None:
        depart = _hm(depart_text)
        arrive_min = depart.hour * 60 + depart.minute + TIANMU_DURATION_MIN
        rows.append(
            BusSchedule(
                route="天目湖班车",
                from_campus=origin,
                to_campus=target,
                depart_at=depart,
                arrive_at=time((arrive_min // 60) % 24, arrive_min % 60),
                weekday_mask=mask,
                note=f"{stops}；1 辆；2026 秋季学期；约 80 分钟，40 元；法定节假日停发",
            )
        )

    for depart_text, west_text in TIANMU_WEEKDAY_OUTBOUND:
        add_tianmu(
            CAMPUS_MINGGUGONG,
            CAMPUS_TIANMUHU,
            depart_text,
            f"明故宫→天目湖巡天楼→天目湖教工公寓（{depart_text} 发车）",
            TIANMU_MASK,
        )
        add_tianmu(
            CAMPUS_JIANGJUNLU,
            CAMPUS_TIANMUHU,
            depart_text,
            f"将军路东区({depart_text})→将军路西区({west_text})→天目湖巡天楼→天目湖教工公寓",
            TIANMU_MASK,
        )

    for depart_text in TIANMU_WEEKDAY_RETURN:
        arrive_h, arrive_m = map(int, depart_text.split(":"))
        next_min = arrive_h * 60 + arrive_m + 5
        next_text = f"{(next_min // 60) % 24:02d}:{next_min % 60:02d}"
        add_tianmu(
            CAMPUS_TIANMUHU,
            CAMPUS_MINGGUGONG,
            depart_text,
            f"天目湖教工公寓({depart_text})→天目湖巡天楼({next_text})→明故宫",
            TIANMU_MASK,
        )
        add_tianmu(
            CAMPUS_TIANMUHU,
            CAMPUS_JIANGJUNLU,
            depart_text,
            f"天目湖教工公寓({depart_text})→天目湖巡天楼({next_text})→将军路西区→将军路东区",
            TIANMU_MASK,
        )

    add_tianmu(
        CAMPUS_MINGGUGONG,
        CAMPUS_TIANMUHU,
        TIANMU_WEEKEND_OUTBOUND,
        "明故宫→天目湖巡天楼→天目湖教工公寓",
        TIANMU_WEEKEND_MASK,
    )
    add_tianmu(
        CAMPUS_JIANGJUNLU,
        CAMPUS_TIANMUHU,
        TIANMU_WEEKEND_OUTBOUND,
        "将军路东区(08:00)→将军路西区(08:05)→天目湖巡天楼→天目湖教工公寓",
        TIANMU_WEEKEND_MASK,
    )
    add_tianmu(
        CAMPUS_TIANMUHU,
        CAMPUS_MINGGUGONG,
        TIANMU_WEEKEND_RETURN,
        "天目湖教工公寓(18:25)→天目湖巡天楼(18:30)→明故宫",
        TIANMU_WEEKEND_MASK,
    )
    add_tianmu(
        CAMPUS_TIANMUHU,
        CAMPUS_JIANGJUNLU,
        TIANMU_WEEKEND_RETURN,
        "天目湖教工公寓(18:25)→天目湖巡天楼(18:30)→将军路西区→将军路东区",
        TIANMU_WEEKEND_MASK,
    )
    return rows


def _events(user_id: int) -> list[CalendarEvent]:
    """周三下午去明故宫开会，周四晚上组会，周五去天目湖做实验。"""
    wed = _next_weekday(2)
    thu = _next_weekday(3)
    fri = _next_weekday(4)
    return [
        CalendarEvent(
            user_id=user_id,
            title="课题组碰头会（明故宫校区）",
            start_at=wed.replace(hour=15, minute=0),
            end_at=wed.replace(hour=16, minute=0),
            location="明故宫校区 5 号楼 208",
            campus=CAMPUS_MINGGUGONG,
            type="event",
            is_fixed=True,
            note="需要坐校车过去",
        ),
        CalendarEvent(
            user_id=user_id,
            title="组会",
            start_at=thu.replace(hour=19, minute=0),
            end_at=thu.replace(hour=20, minute=30),
            location="线上（腾讯会议）",
            campus=CAMPUS_OTHER,
            type="event",
            is_fixed=True,
            note="",
        ),
        CalendarEvent(
            user_id=user_id,
            title="天目湖校区实验课",
            start_at=fri.replace(hour=15, minute=0),
            end_at=fri.replace(hour=16, minute=30),
            location="天目湖校区 实验楼 B210",
            campus=CAMPUS_TIANMUHU,
            type="event",
            is_fixed=True,
            note="来回各 80 分钟，要提前出发",
        ),
    ]


def _tasks(user_id: int) -> list[Task]:
    """8 条待办：有截止日期的、没截止日期的、长任务、跨校区的。"""
    now = datetime.now()
    raw = [
        ("课设需求文档（软件工程）", "课程设计第 4 份报告的输入", 5, 240, now + timedelta(days=4)),
        ("数据库大作业 ER 图", "画完再写建表语句", 4, 120, now + timedelta(days=3)),
        ("英语六级真题一套", "听力 + 阅读", 3, 90, now + timedelta(days=2)),
        ("复习操作系统第 4 章", "进程调度算法", 3, 60, now + timedelta(days=1)),
        ("提交竞赛报名表", "开放原子大赛，需要导师签字", 4, 30, now + timedelta(days=1, hours=6)),
        ("整理文献综述", "读 5 篇论文并做笔记", 2, 180, now + timedelta(days=7)),
        ("给导师发周报", "每周五下午", 3, 20, now + timedelta(days=2, hours=4)),
        ("去明故宫交材料", "学院盖章，只能工作日", 4, 60, now + timedelta(days=5), CAMPUS_MINGGUGONG),
    ]
    tasks = []
    for item in raw:
        title, note, priority, minutes, deadline = item[:5]
        campus = item[5] if len(item) > 5 else ""
        tasks.append(
            Task(
                user_id=user_id,
                title=title,
                note=note,
                priority=priority,
                estimate_min=minutes,
                deadline=deadline,
                status=TASK_TODO,
                tags=[],
                campus=campus,
                created_by="user",
            )
        )
    return tasks


def _knowledge() -> tuple[list[KnowledgeDoc], list[KnowledgeChunk]]:
    """知识库文档：这些是"要读的说明"，和要参与计算的校车时刻表分开放。"""
    docs = [
        (
            "教学周与节假日安排",
            "校历",
            "本学期共 18 个教学周，第 18 周为考试周。"
            "国庆、元旦等法定节假日按学校通知停课，不安排课程。"
            "调课周的周六会按工作日上课，排计划时要留意。",
        ),
        (
            "宿舍门禁与作息",
            "作息",
            "宿舍楼 23:30 关门，晚归需要登记。"
            "建议 23:00 前结束需要外出的安排，避免赶不上门禁。"
            "早上 7:00 之前宿舍区比较安静，适合背书但不宜安排会议。",
        ),
        (
            "图书馆与自习室开放时间",
            "设施",
            "图书馆 8:00-22:30 开放，考试周延长到 23:00。"
            "自习室需要提前在系统预约，四人以上可以申请研讨间。"
            "周末上午座位紧张，建议提前一天预约。",
        ),
        (
            "校区通勤指南",
            "通勤",
            "明故宫校区与将军路校区之间校车约 30 分钟，工作日班次密集，单程 4 元；"
            "周末及节假日也有班次。"
            "天目湖班车工作日 06:45、08:00、12:15、14:15 从明故宫/将军路发往天目湖，"
            "10:35、13:05、16:05、18:25 从天目湖返回；周末 08:00 去、18:25 回；"
            "单程约 80 分钟、40 元，法定节假日停发。"
            "明故宫乘车点在西门南侧车辆运输中心；将军路东区在图书馆门口天桥下，"
            "西区在 6 号教学楼西侧、行政楼对面，游泳馆东北侧也有站点；"
            "天目湖乘车点在南山苑食堂与巡天楼之间，西门教师公寓旁也有站点。"
            "将军路东区始发班次预留 15 个座位给西区师生；上车刷微信或支付宝，无需预约。"
            f"更全的乘车说明与时刻表见：{TRANSIT_MORE_URL}",
        ),
        (
            "规划原则",
            "规则",
            "硬约束优先：课程、固定会议、校车时刻不能被任务覆盖。"
            "跨校区任务先排，因为可用时间窗最少。"
            "单条任务超过 90 分钟要拆块，避免找不到连续空档。"
            "同一件事不要在同一天堆超过 3 小时，容易疲劳且执行率低。",
        ),
    ]

    doc_rows: list[KnowledgeDoc] = []
    chunk_rows: list[KnowledgeChunk] = []
    for title, category, content in docs:
        doc = KnowledgeDoc(title=title, category=category, content=content, version="2026")
        doc_rows.append(doc)

    return doc_rows, chunk_rows


def _memories(user_id: int) -> list[Memory]:
    return [
        Memory(user_id=user_id, kind="fact", content="周三下午通常要去明故宫校区开会", source="user", confidence=90),
        Memory(user_id=user_id, kind="preference", content="晚上 9 点后不安排需要高度专注的任务", source="user", confidence=85),
        Memory(user_id=user_id, kind="rule", content="每天总任务时长不要超过 6 小时", source="user", confidence=80),
        Memory(user_id=user_id, kind="rule", content="跨校区办事要预留校车和步行时间", source="user", confidence=85),
    ]


def seed_demo(db: Session) -> dict:
    """创建演示账号和数据。已存在则直接返回，反复运行安全。"""
    exists = db.scalar(select(User).where(User.username == DEMO_USERNAME))
    if exists is not None:
        return {"created": False, "username": DEMO_USERNAME, "password": DEMO_PASSWORD}

    from app.core.security import hash_password  # 放在函数内，避免脚本导入顺序问题

    user = User(
        username=DEMO_USERNAME,
        email="demo@example.com",
        nickname="小航",
        password_hash=hash_password(DEMO_PASSWORD),
    )
    db.add(user)
    db.flush()

    db.add(UserPreference(user_id=user.id, wake_time=time(7, 0), sleep_time=time(23, 30)))
    db.add_all(_courses(user.id))
    buses = _buses()
    db.add_all(buses)
    db.add_all(_events(user.id))
    db.add_all(_tasks(user.id))
    db.add_all(_memories(user.id))

    doc_rows, _ = _knowledge()
    db.add_all(doc_rows)
    db.flush()
    for doc in doc_rows:
        for seq, chunk in enumerate(_split_chunks(doc.content)):
            db.add(KnowledgeChunk(doc_id=doc.id, seq=seq, content=chunk, embedding=[]))

    db.commit()

    return {
        "created": True,
        "username": DEMO_USERNAME,
        "password": DEMO_PASSWORD,
        "courses": 7,
        "buses": len(buses),
        "events": 3,
        "tasks": 8,
        "knowledge_docs": len(doc_rows),
        "memories": 4,
    }
