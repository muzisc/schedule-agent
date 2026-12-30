"""路由汇总。

main.py 只 include 这一个 router，加新模块时改这里一行即可。
"""

from fastapi import APIRouter

from app.api import (
    assistant,
    auth,
    courses,
    dashboard,
    demo,
    events,
    knowledge,
    memories,
    plans,
    reminders,
    runs,
    schedule,
    system,
    tasks,
)

router = APIRouter()
router.include_router(system.router)
router.include_router(auth.router)
router.include_router(assistant.router)
router.include_router(courses.router)
router.include_router(events.router)
router.include_router(tasks.router)
router.include_router(dashboard.router)
router.include_router(plans.router)
router.include_router(runs.router)
router.include_router(memories.router)
router.include_router(knowledge.router)
router.include_router(reminders.router)
router.include_router(schedule.router)
router.include_router(demo.router)
