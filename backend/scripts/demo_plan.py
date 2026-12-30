"""命令行演示：不连数据库、不开前端，直接看排程引擎怎么工作。

用法（在 backend 目录下）：
    python scripts/demo_plan.py
    python scripts/demo_plan.py --days 7 --verbose

脚本使用内置样例独立运行排程引擎。
页面上的实际结果还取决于当前用户、日期、课表与班次。
"""

import argparse
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import (  # noqa: E402
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
)
from app.services.planning_engine import (  # noqa: E402
    BusLeg,
    CourseSpec,
    EngineContext,
    EventSpec,
    Preferences,
    TaskSpec,
    generate,
    metrics,
)
from seeds.demo_data import _buses as seed_buses  # noqa: E402


def build_context(days: int) -> EngineContext:
    """构造一个"典型的一周"：7 门课 + 一次跨校区会议 + 8 件待办。"""

    courses = [
        CourseSpec(0, time(8, 0), time(9, 40), "软件工程", CAMPUS_JIANGJUNLU),
        CourseSpec(0, time(14, 0), time(15, 40), "数据库原理", CAMPUS_JIANGJUNLU),
        CourseSpec(1, time(10, 0), time(11, 40), "计算机网络", CAMPUS_JIANGJUNLU),
        CourseSpec(2, time(8, 0), time(9, 40), "操作系统", CAMPUS_JIANGJUNLU),
        CourseSpec(2, time(16, 0), time(17, 40), "大学英语", CAMPUS_JIANGJUNLU),
        CourseSpec(3, time(14, 0), time(15, 40), "软件工程实验", CAMPUS_JIANGJUNLU),
        CourseSpec(4, time(8, 0), time(9, 40), "形势与政策", CAMPUS_JIANGJUNLU),
    ]

    buses = [
        BusLeg(
            row.from_campus,
            row.to_campus,
            row.depart_at,
            row.arrive_at,
            row.weekday_mask,
            row.route,
        )
        for row in seed_buses()
    ]

    start = date.today()
    # 把会议放在"下一个周三"，保证演示时一定落在规划窗口里
    wednesday = start + timedelta(days=(2 - start.weekday()) % 7 or 7)
    events = [
        EventSpec(
            "课题组碰头会（明故宫）",
            datetime.combine(wednesday, time(15, 0)),
            datetime.combine(wednesday, time(16, 0)),
            CAMPUS_MINGGUGONG,
        )
    ]

    now = datetime.now()
    tasks = [
        TaskSpec(1, "课设需求规格说明书", 5, 240, now + timedelta(days=4)),
        TaskSpec(2, "数据库大作业 ER 图", 4, 120, now + timedelta(days=3)),
        TaskSpec(3, "英语六级真题", 3, 90, now + timedelta(days=2)),
        TaskSpec(4, "复习操作系统第 4 章", 3, 60, now + timedelta(days=1)),
        TaskSpec(5, "提交竞赛报名表", 4, 30, now + timedelta(days=1, hours=6)),
        TaskSpec(6, "整理文献综述", 2, 180, now + timedelta(days=7)),
        TaskSpec(7, "给导师发周报", 3, 20, now + timedelta(days=2, hours=4)),
        TaskSpec(8, "去明故宫交材料", 4, 60, now + timedelta(days=5), campus=CAMPUS_MINGGUGONG),
    ]

    prefs = Preferences(
        wake=time(7, 0),
        sleep=time(23, 30),
        focus_block_min=50,
        buffer_min=10,
        daily_limit_min=360,
        home_campus=CAMPUS_JIANGJUNLU,
    )
    return EngineContext(start, days, prefs, courses, events, buses, tasks)


def print_result(result, verbose: bool) -> None:
    print("=" * 74)
    print(f"共安排 {len(result.items)} 条，冲突 {len(result.conflicts)} 个，"
          f"修复 {result.rounds} 轮，总时长 {result.total_minutes} 分钟")
    print("=" * 74)

    current_day = None
    for item in result.items:
        if item.start.date() != current_day:
            current_day = item.start.date()
            weekday = "一二三四五六日"[current_day.weekday()]
            print(f"\n【{current_day:%Y-%m-%d} 周{weekday}】")
        tail = f"  ({item.part}/{item.parts})" if item.parts > 1 else ""
        print(f"  {item.start:%H:%M}-{item.end:%H:%M}  {item.title}{tail}")
        if verbose:
            print(f"              └ {item.reason}")

    if result.unplaced:
        print("\n没排进去：")
        for task in result.unplaced:
            print(f"  - {task.label}")

    if result.conflicts:
        print("\n冲突：")
        for conflict in result.conflicts:
            print(f"  - [{conflict.kind}] {conflict.message}")

    for note in result.notes:
        print(f"\n提示：{note}")

    print("\n指标：", metrics(result))


def main() -> None:
    parser = argparse.ArgumentParser(description="排程引擎命令行演示")
    parser.add_argument("--days", type=int, default=7, help="规划天数，默认 7")
    parser.add_argument("--verbose", action="store_true", help="显示每条安排的理由")
    args = parser.parse_args()

    context = build_context(args.days)
    result = generate(context)
    print_result(result, args.verbose)


if __name__ == "__main__":
    main()
