"""全项目共用的常量。

为什么不散落在各处：校区名、状态值会被数据库、接口、前端同时使用，
集中定义后改名只需要动这里。
"""

# ---------- 校区 ----------
CAMPUS_JIANGJUNLU = "将军路校区"
CAMPUS_MINGGUGONG = "明故宫校区"
CAMPUS_TIANMUHU = "天目湖校区"
CAMPUS_INNOVATION = "国际创新港"
CAMPUS_OTHER = "其他"

NAMED_CAMPUSES = [
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
    CAMPUS_TIANMUHU,
    CAMPUS_INNOVATION,
]
CAMPUSES = [*NAMED_CAMPUSES, CAMPUS_OTHER]

# 默认"用户常在"的校区，跨校区通勤从这里出发
HOME_CAMPUS = CAMPUS_JIANGJUNLU

# ---------- 任务状态 ----------
TASK_TODO = "todo"  # 想做但还没排进计划
TASK_PLANNED = "planned"  # 已被某个计划占用
TASK_DOING = "doing"
TASK_DONE = "done"
TASK_CANCELLED = "cancelled"

TASK_STATUSES = [TASK_TODO, TASK_PLANNED, TASK_DOING, TASK_DONE, TASK_CANCELLED]

# ---------- 计划状态 ----------
PLAN_DRAFT = "draft"  # 草稿态：用户确认前不产生任何副作用
PLAN_ACTIVE = "active"
PLAN_ARCHIVED = "archived"

PLAN_STATUSES = [PLAN_DRAFT, PLAN_ACTIVE, PLAN_ARCHIVED]

# ---------- Agent 运行 ----------
RUN_RUNNING = "running"
RUN_SUCCEEDED = "succeeded"
RUN_FAILED = "failed"

RUN_MODES = ["live", "mock"]

# ---------- 提醒 ----------
REMINDER_PENDING = "pending"
REMINDER_SENT = "sent"
REMINDER_FAILED = "failed"
REMINDER_CANCELLED = "cancelled"

# ---------- 时间粒度 ----------
SLOT_MINUTES = 15  # 排程的最小时间格子
WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
