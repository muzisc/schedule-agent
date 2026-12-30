"""用最新的班车时刻表刷新数据库（不动课程/任务/计划）。

用法（在 backend 目录下）：
    python scripts/refresh_transit_data.py
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete, select  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models.bus import BusSchedule  # noqa: E402
from app.models.knowledge import KnowledgeChunk, KnowledgeDoc  # noqa: E402
from app.services.knowledge_service import split_chunks  # noqa: E402
from seeds.demo_data import _buses, _knowledge  # noqa: E402

GUIDE_TITLE = "校区通勤指南"


def refresh_buses(db) -> int:
    rows = _buses()
    db.execute(delete(BusSchedule))
    db.add_all(rows)
    return len(rows)


def refresh_transit_guide(db) -> bool:
    guide = next(doc for doc in _knowledge()[0] if doc.title == GUIDE_TITLE)
    existing = db.scalar(select(KnowledgeDoc).where(KnowledgeDoc.title == GUIDE_TITLE))
    if existing is None:
        existing = guide
        db.add(existing)
        db.flush()
    else:
        existing.category = guide.category
        existing.content = guide.content
        existing.version = guide.version
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.doc_id == existing.id))

    for seq, chunk in enumerate(split_chunks(existing.content)):
        db.add(KnowledgeChunk(doc_id=existing.id, seq=seq, content=chunk, embedding=[]))
    return True


def main() -> None:
    with SessionLocal() as db:
        count = refresh_buses(db)
        refresh_transit_guide(db)
        db.commit()
    print(f"已刷新 {count} 条班车时刻，并更新知识库《{GUIDE_TITLE}》")


if __name__ == "__main__":
    main()
