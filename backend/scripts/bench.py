"""性能基准：给测试报告提供真实数字。

用法（在 backend 目录下）：
    python scripts/bench.py

测两类东西：
1. 排程引擎：不同任务量下的耗时（纯计算，不含数据库和大模型）；
2. 接口：mock 模式下连续生成计划，看 P95 延迟。
"""

import statistics
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import CAMPUS_JIANGJUNLU, CAMPUS_MINGGUGONG  # noqa: E402
from app.services.planning_engine import (  # noqa: E402
    BusLeg,
    CourseSpec,
    EngineContext,
    EventSpec,
    Preferences,
    TaskSpec,
    generate,
)

PREFS = Preferences(
    wake=dtime(7, 0),
    sleep=dtime(23, 30),
    focus_block_min=50,
    buffer_min=10,
    daily_limit_min=360,
    home_campus=CAMPUS_JIANGJUNLU,
)


def make_context(task_count: int, days: int = 7) -> EngineContext:
    courses = [
        CourseSpec(weekday, dtime(8, 0), dtime(9, 40), "课程", CAMPUS_JIANGJUNLU)
        for weekday in range(5)
    ]
    buses = [
        BusLeg(CAMPUS_JIANGJUNLU, CAMPUS_MINGGUGONG, dtime(10, 0), dtime(10, 35), "12345"),
        BusLeg(CAMPUS_MINGGUGONG, CAMPUS_JIANGJUNLU, dtime(13, 0), dtime(13, 35), "12345"),
    ]
    start = date.today()
    events = [
        EventSpec(
            "会议",
            datetime.combine(start + timedelta(days=2), dtime(15, 0)),
            datetime.combine(start + timedelta(days=2), dtime(16, 0)),
            CAMPUS_MINGGUGONG,
        )
    ]
    tasks = [
        TaskSpec(
            id=index,
            title=f"任务{index}",
            priority=(index % 5) + 1,
            estimate_min=30 + (index % 4) * 30,
            deadline=datetime.now() + timedelta(days=1 + index % 6),
            campus=CAMPUS_MINGGUGONG if index % 17 == 0 else "",
        )
        for index in range(1, task_count + 1)
    ]
    return EngineContext(start, days, PREFS, courses, events, buses, tasks)


def bench_engine() -> None:
    print("排程引擎（纯计算，单次）")
    print(f"{'任务数':>8} {'平均':>10} {'P95':>10} {'排入':>8} {'未排':>8}")
    for count in (50, 200, 500):
        samples = []
        placed = unplaced = 0
        for _ in range(5):
            context = make_context(count)
            started = time.perf_counter()
            result = generate(context)
            samples.append((time.perf_counter() - started) * 1000)
            placed, unplaced = len(result.items), len(result.unplaced)
        samples.sort()
        p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
        print(f"{count:>8} {statistics.mean(samples):>9.1f}ms {p95:>9.1f}ms {placed:>8} {unplaced:>8}")


def bench_api() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "demo", "password": "123456"}
    ).json()
    if login["code"] != 0:
        print("跳过接口基准：演示账号不存在（先运行 scripts/init_db.py）")
        return
    headers = {"Authorization": f"Bearer {login['data']['access_token']}"}
    client.post("/api/demo/mock-mode", json={"enabled": True}, headers=headers)

    samples = []
    for index in range(5):
        started = time.perf_counter()
        response = client.post(
            "/api/plans/generate",
            json={"goal": f"把课设需求文档写完，第 {index} 次", "horizon_days": 7},
            headers=headers,
        )
        samples.append((time.perf_counter() - started) * 1000)
        assert response.status_code == 200, response.text

    samples.sort()
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    print("\n接口（mock 模式，含数据库读写，实际节点数取决于运行分支）")
    print(f"  平均 {statistics.mean(samples):.0f}ms，P95 {p95:.0f}ms，最大 {max(samples):.0f}ms")

    client.post("/api/demo/mock-mode", json={"enabled": None}, headers=headers)


if __name__ == "__main__":
    bench_engine()
    bench_api()
