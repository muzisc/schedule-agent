"""长期记忆。

记什么：用户的作息偏好、固定约束（"周三晚上要开会"）、从反馈里学到的原则
（"不要把一天排太满"）。

怎么用：规划时检索最相关的几条，塞进 planner 的上下文；
解释时作为 citations，让用户看到"为什么这么排"。

怎么控：用户可以查看和删除（见 /api/memories），删除后不再参与排序。
"""

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import Memory
from app.services.retrieval import search as tfidf_search

# 反馈标签 → 学到的一条原则
FEEDBACK_RULES = {
    "太满": ("不要把一天排太满，尽量留出休息时间", "rule"),
    "晚上": ("晚上尽量不安排需要高度专注的任务", "preference"),
    "太早": ("早上 9 点前不要安排任务", "preference"),
    "顺序": ("先做有明确截止时间的事", "rule"),
    "跨校区": ("去其他校区办事要预留校车和步行时间", "rule"),
}

# 只有这些词才说明"以后都这样"，否则只当某一次的意见，不写进长期记忆。
RECURRING_MARKERS = ("以后", "每次", "平时", "每天", "每周", "工作日", "总是", "一直", "都")
ONE_OFF_MARKERS = (
    "今天", "明天", "后天", "周一", "周二", "周三", "周四", "周五", "周六", "周日",
    "这次", "那天", "当天", "临时",
)


def is_recurring_preference(text: str) -> bool:
    """判断一句话是不是长期偏好，而不是某一天的一次性要求。"""
    text = (text or "").strip()
    if not text:
        return False
    if any(word in text for word in ONE_OFF_MARKERS):
        return False
    return any(word in text for word in RECURRING_MARKERS)


def _add_unique(
    db: Session,
    user_id: int,
    content: str,
    kind: str,
    source: str,
    confidence: int,
) -> Memory | None:
    """同一条记忆只存一份，重复反馈只提高可信度。"""
    existing = db.scalar(
        select(Memory).where(Memory.user_id == user_id, Memory.content == content)
    )
    if existing is not None:
        existing.confidence = max(existing.confidence, confidence)
        return None
    return add(db, user_id, content, kind=kind, source=source, confidence=confidence)



def add(
    db: Session,
    user_id: int,
    content: str,
    kind: str = "preference",
    source: str = "user",
    confidence: int = 80,
) -> Memory:
    memory = Memory(
        user_id=user_id,
        kind=kind,
        content=content,
        source=source,
        confidence=confidence,
    )
    db.add(memory)
    return memory


def list_all(db: Session, user_id: int) -> list[Memory]:
    return list(
        db.scalars(
            select(Memory)
            .where(Memory.user_id == user_id)
            .order_by(Memory.created_at.desc())
        ).all()
    )


_WEEKDAY = re.compile(
    r"(?:周|星期|礼拜)([一二三四五六日天])"
    r"(?:\s*[至到~～—-]\s*(?:周|星期|礼拜)?([一二三四五六日天]))?"
)


def _applies_on(content: str, weekdays: set[int]) -> bool:
    """排除只在规划范围外生效的记忆，支持周一至周五等日期范围。"""
    days = set()
    # 将“周一、三、五”展开后再判断，避免漏掉后面的星期。
    expanded = re.sub(
        r"(?:周|星期|礼拜)[一二三四五六日天](?:、[一二三四五六日天])+",
        lambda match: match[0].replace("、", "、周"),
        content,
    )
    for start, end in _WEEKDAY.findall(expanded):
        first = "一二三四五六日".index(start.replace("天", "日"))
        last = "一二三四五六日".index(end.replace("天", "日")) if end else first
        days.update((first + i) % 7 for i in range((last - first) % 7 + 1))
    if "周末" in content:
        days.update((5, 6))
    if "工作日" in content:
        days.update(range(5))
    return not days or not days.isdisjoint(weekdays)


def search(
    db: Session, user_id: int, query: str, top_k: int = 3, *, weekdays: set[int] | None = None
) -> list[dict]:
    rows = list(db.scalars(select(Memory).where(Memory.user_id == user_id)).all())
    if weekdays is not None and len(weekdays) < 7:
        rows = [row for row in rows if _applies_on(row.content, weekdays)]
    if not rows:
        return []

    docs = [
        {
            "text": memory.content,
            "meta": {
                "id": memory.id,
                "kind": memory.kind,
                "source": memory.source,
                "confidence": memory.confidence,
            },
        }
        for memory in rows
    ]
    return [
        {
            "score": round(score, 3),
            "id": doc["meta"]["id"],
            "content": doc["text"],
            "kind": doc["meta"]["kind"],
            "source": doc["meta"]["source"],
        }
        for score, doc in tfidf_search(query, docs, top_k=top_k)
    ]


def touch(db: Session, memory_ids: list[int]) -> None:
    """记录记忆被用过，方便以后按"使用频率"排序。"""
    if not memory_ids:
        return
    now = datetime.now()
    for memory in db.scalars(select(Memory).where(Memory.id.in_(memory_ids))).all():
        memory.hit_count += 1
        memory.last_used_at = now


def learn_from_feedback(db: Session, user_id: int, tags: str, comment: str) -> list[str]:
    """把用户反馈转成长期记忆。

    只记两类：
    1. 标签能对应到明确原则（太满、晚上、太早、顺序、跨校区）；
    2. 评论里明确出现“以后/每次/平时……”且没有“今天/周五……”这类一次性词。

    像“中午我要睡午觉”这种某一天的意见，不写进长期记忆；
    否则下一次规划会被当成永久偏好，越积越多。
    """
    learned: list[str] = []
    seen: set[str] = set()
    text = f"{tags or ''} {comment or ''}".strip()

    for keyword, (content, kind) in FEEDBACK_RULES.items():
        if keyword in text and content not in seen:
            if _add_unique(db, user_id, content, kind, "feedback", 70) is not None:
                learned.append(content)
            seen.add(content)

    if (
        comment
        and len(comment) <= 60
        and not learned
        and is_recurring_preference(comment)
    ):
        content = f"用户偏好：{comment}"
        if _add_unique(db, user_id, content, "preference", "feedback", 60) is not None:
            learned.append(content)

    return learned


def as_texts(memories: list[dict]) -> list[str]:
    return [item["content"] for item in memories]
