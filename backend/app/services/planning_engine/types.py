"""排程引擎的数据结构。

这个包刻意**不 import 数据库、也不 import FastAPI**：
引擎只认下面这些 dataclass，所以可以脱离 Web 服务直接单测，
`scripts/demo_plan.py` 就是这么跑的。

术语约定：
- 时间一律用"不带时区的本地 datetime"，因为整个课程设计只有一个时区；
- weekday 用 0=周一 … 6=周日，和 Python 的 date.weekday() 一致。
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from app.core.constants import NAMED_CAMPUSES


@dataclass(frozen=True)
class Preferences:
    """用户的排程偏好，全部有默认值。"""

    wake: time = time(7, 30)
    sleep: time = time(23, 30)
    focus_block_min: int = 50  # 低于这个时长的碎片不排
    buffer_min: int = 10  # 两件事之间的缓冲
    daily_limit_min: int = 360  # 单日任务总时长上限
    avoid_weekend: bool = False
    home_campus: str = ""  # 跨校区时从这里出发
    semester_start: date | None = None  # 第一周第一天（用来判断课程第几周生效）
    avoid_noon: bool = False  # 12:00-14:00 留出来午休，不排任务

    # 按日期保留的原计划用量，不计入新增安排的统计。
    reserved_minutes: tuple[tuple[str, int], ...] = ()
    work_limit_min: int | None = None  # 仅限制本次新增工作，不挤掉原计划

    @property
    def new_daily_limit(self) -> int:
        return min(self.daily_limit_min, self.work_limit_min or self.daily_limit_min)

    def requires_commute(self, campus: str) -> bool:
        """只有明确的异校区才需要校车，旧草稿中的“其他”不代表跨校区。"""
        return campus in NAMED_CAMPUSES and campus != self.home_campus


@dataclass(frozen=True)
class CourseSpec:
    """一门每周重复的课。weeks 为空表示每周都上。"""

    weekday: int
    start: time
    end: time
    title: str
    campus: str = ""
    weeks: frozenset[int] | None = None


@dataclass(frozen=True)
class EventSpec:
    """一条固定日程（绝对时间）。"""

    title: str
    start: datetime
    end: datetime
    campus: str = ""
    is_travel: bool = False


@dataclass(frozen=True)
class BusLeg:
    """一趟校车。weekday_mask 里 1=周一 … 7=周日。"""

    from_campus: str
    to_campus: str
    depart: time
    arrive: time
    weekday_mask: str = "12345"
    route: str = ""

    def runs_on(self, weekday: int) -> bool:
        return str(weekday + 1) in self.weekday_mask

    @property
    def duration_min(self) -> int:
        depart = self.depart.hour * 60 + self.depart.minute
        arrive = self.arrive.hour * 60 + self.arrive.minute
        if arrive < depart:
            arrive += 24 * 60
        return arrive - depart


@dataclass(frozen=True)
class TaskSpec:
    """一件待办。campus 为空表示"就在常在校区做"。"""

    id: int | None
    title: str
    priority: int = 3
    estimate_min: int = 60
    deadline: datetime | None = None
    earliest_start: datetime | None = None
    campus: str = ""
    tags: tuple[str, ...] = ()
    requested_day: date | None = None
    daily_limit_min: int | None = None  # 单项任务的每日工时上限

    @property
    def latest_finish(self) -> datetime | None:
        """指定当天的活动不可跨日顺延，此限制不写成待办的截止时间。"""
        if self.requested_day is None:
            return self.deadline
        end = datetime.combine(self.requested_day + timedelta(days=1), time.min)
        return min(end, self.deadline) if self.deadline else end

    @property
    def label(self) -> str:
        return f"{self.title}（P{self.priority}，{self.estimate_min} 分钟）"


@dataclass(frozen=True)
class BusyBlock:
    """一段被占用的时间：课、固定日程、睡眠、通勤。"""

    start: datetime
    end: datetime
    title: str
    kind: str  # course / event / sleep / commute
    campus: str = ""

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return start < self.end and end > self.start


@dataclass
class PlannedItem:
    """排进计划的一条安排。part/parts 用于标记被拆分的长任务。"""

    task_id: int | None
    title: str
    start: datetime
    end: datetime
    campus: str = ""
    reason: str = ""
    part: int = 1
    parts: int = 1

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass(frozen=True)
class Conflict:
    """一条冲突。kind 决定修复策略。"""

    kind: str  # overlap / busy_overlap / daily_load / deadline_miss / buffer / unplaced
    message: str
    item_indexes: tuple[int, ...] = ()
    task_ids: tuple[int, ...] = ()


@dataclass
class PlanResult:
    """一次规划的完整结果。"""

    items: list[PlannedItem] = field(default_factory=list)
    unplaced: list[TaskSpec] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    rounds: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def total_minutes(self) -> int:
        return sum(item.minutes for item in self.items)

    @property
    def ok(self) -> bool:
        return not self.conflicts
