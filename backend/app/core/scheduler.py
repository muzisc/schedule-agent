"""后台调度器：每 60 秒扫一次到点提醒。

为什么不用 Celery + Redis：本项目只有一个进程、任务量每分钟几条，
APScheduler 足够；少一个中间件，演示时少一个能挂的地方。
"""

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings
from app.core.db import SessionLocal
from app.services import reminder_service

logger = logging.getLogger(__name__)

_scheduler: AsyncIOScheduler | None = None


def _tick() -> None:
    """独立开 session，不复用请求的 session（调度器没有请求上下文）。"""
    with SessionLocal() as db:
        try:
            stats = reminder_service.tick(db)
        except Exception:  # noqa: BLE001 - 调度器必须吞掉异常，否则整个 job 会停
            logger.exception("提醒任务执行失败")
            return
    if stats["due"]:
        logger.info("提醒扫描：到期 %s 条，发送 %s 条", stats["due"], stats["sent"])


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = AsyncIOScheduler(timezone=settings.timezone)
    _scheduler.add_job(_tick, "interval", seconds=60, id="reminder-tick", max_instances=1)
    _scheduler.start()
    logger.info("提醒调度器已启动（每 60 秒）")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
