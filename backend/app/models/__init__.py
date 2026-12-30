"""集中导入全部模型。

作用：只要 `import app.models`，Base.metadata 里就注册了所有表，
建表脚本（scripts/init_db.py）才能一次把表全建出来。
"""

from app.models.agent import AgentRun, AgentStep, Conversation, Message
from app.models.base import TimestampMixin
from app.models.bus import BusSchedule
from app.models.course import CalendarEvent, Course
from app.models.knowledge import KnowledgeChunk, KnowledgeDoc, Memory
from app.models.plan import Plan, PlanItem
from app.models.reminder import Feedback, Reminder
from app.models.task import Task
from app.models.user import User, UserPreference

__all__ = [
    "AgentRun",
    "AgentStep",
    "BusSchedule",
    "CalendarEvent",
    "Conversation",
    "Course",
    "Feedback",
    "KnowledgeChunk",
    "KnowledgeDoc",
    "Memory",
    "Message",
    "Plan",
    "PlanItem",
    "Reminder",
    "Task",
    "TimestampMixin",
    "User",
    "UserPreference",
]
