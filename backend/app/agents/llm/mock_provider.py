"""离线 mock 模型。

存在的意义：
- 单元测试不花钱、不依赖网络；
- 演示现场断网时，一键切 mock 还能把流程演完；
- 在没有 API Key 的机器上也能跑通整个项目。

按用途分派给本地规则函数，输出经 Pydantic 校验后返回。
离线模式记录的 token 数是估算值，不代表真实模型计费。
"""

import math
import re
from datetime import datetime, timedelta

from pydantic import BaseModel

from app.agents import workload
from app.agents.llm.base import LLMResult
from app.core.constants import (
    CAMPUS_JIANGJUNLU,
    CAMPUS_MINGGUGONG,
    CAMPUS_TIANMUHU,
)

WEEKDAY_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

CN_DIGITS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

TIME_RE = re.compile(
    r"(今天|明天|后天|今晚|下周[一二三四五六日天]|这周[一二三四五六日天])?"
    r"\s*(上午|下午|中午|晚上|早上)?\s*"
    r"(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*[点:：]\s*(半|\d{1,2})?"
)

# 关键词 → 预计耗时（分钟）。顺序重要：先匹配更具体的。
ESTIMATE_HINTS = [
    ("文档", 180),
    ("报告", 150),
    ("论文", 180),
    ("综述", 180),
    ("复习", 90),
    ("真题", 90),
    ("作业", 120),
    ("画图", 90),
    ("PPT", 60),
    ("报名表", 30),
    ("周报", 20),
    ("开会", 60),
    ("组会", 90),
]

CAMPUS_HINTS = [
    ("天目湖", CAMPUS_TIANMUHU),
    ("明故宫", CAMPUS_MINGGUGONG),
    ("将军路", CAMPUS_JIANGJUNLU),
]


def _extract_campus(goal: str) -> str:
    for keyword, campus in CAMPUS_HINTS:
        if keyword in goal:
            return campus
    return ""


def _estimate(goal: str) -> int:
    for keyword, minutes in ESTIMATE_HINTS:
        if keyword in goal:
            return minutes
    return 60


TIME_PREFIX = re.compile(r"^(下?周[一二三四五六日天]|这周|本周|明天|后天|今天|今晚|周末|待会儿?|等会儿?|一会儿?)[前之内]*")
CLOCK_PREFIX = re.compile(
    r"^(上午|下午|中午|晚上|早上)?\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*[点:：]\s*(半|\d{1,2})?分?"
)

# 以这些词开头的句子是约束，不是任务
CONSTRAINT_PATTERN = re.compile(
    r"^(每天|别|不要|尽量|最好|除了|记住|注意|提前|最多|最少|只能|争取)"
)


def _parse_cn_int(value: str) -> int:
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        tens = CN_DIGITS.get(left, 1) if left else 1
        ones = CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return CN_DIGITS.get(value, 0)


def _date_for(prefix: str | None, today: datetime) -> datetime:
    if not prefix or prefix in ("今天", "今晚"):
        return today
    if prefix == "明天":
        return today + timedelta(days=1)
    if prefix == "后天":
        return today + timedelta(days=2)
    match = re.match(r"(下周|这周|本周)([一二三四五六日天])", prefix)
    if match:
        target = WEEKDAY_INDEX[match.group(2)]
        if match.group(1) == "下周":
            days = 7 - today.weekday() + target
        else:
            days = target - today.weekday()
            if days < 0:
                days += 7
        return today + timedelta(days=days)
    return today


def _time_point(goal: str, today: datetime) -> datetime | None:
    """从"明天下午五点"里取出具体时刻；没有钟点就返回 None。"""
    match = TIME_RE.search(goal)
    if not match:
        return None
    day_text, period, hour_text, minute_text = match.groups()
    hour = _parse_cn_int(hour_text)
    minute = 30 if minute_text == "半" else int(minute_text or 0)
    if period in ("下午", "晚上", "中午") and hour < 12:
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    point = _date_for(day_text, today).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )
    if (
        not period and day_text in (None, "今天") and 1 <= hour < 12
        and re.search(r"(待会|等会|一会)儿?", goal[:match.start()])
        and point < today <= point + timedelta(hours=12)
    ):
        point += timedelta(hours=12)
    return point


def _extract_earliest(goal: str, today: datetime) -> datetime | None:
    """“明天下午五点去”是开始时间；“五点前完成”才是截止时间。"""
    match = TIME_RE.search(goal)
    if not match:
        return None
    tail = goal[match.end() : match.end() + 4]
    if any(word in tail for word in ("前", "之前", "截止", "完成")):
        return None
    return _time_point(goal, today)


def _extract_deadline(goal: str, today: datetime) -> datetime | None:
    point = _time_point(goal, today)
    if point is not None and any(word in goal for word in ("前", "之前", "截止")):
        return point

    match = re.search(r"下(?:周|星期)([一二三四五六日天])", goal)
    if match:
        target = WEEKDAY_INDEX[match.group(1)]
        days_ahead = (target - today.weekday()) % 7 or 7
        return (today + timedelta(days=days_ahead)).replace(
            hour=22, minute=0, second=0, microsecond=0
        )

    if "后天" in goal:
        return (today + timedelta(days=2)).replace(hour=22, minute=0, second=0, microsecond=0)
    if "明天" in goal:
        return (today + timedelta(days=1)).replace(hour=22, minute=0, second=0, microsecond=0)

    match = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", goal)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        year = today.year if month >= today.month else today.year + 1
        try:
            return datetime(year, month, day, 22, 0)
        except ValueError:
            return None
    return None


def _clean_title(segment: str) -> str:
    title = segment.strip()
    # 去掉"下周三前""明天"这类时间前缀，标题里不该出现
    for _ in range(4):
        new_title = TIME_PREFIX.sub("", title)
        new_title = CLOCK_PREFIX.sub("", new_title)
        if new_title == title:
            break
        title = new_title
    for prefix in ("帮我把", "帮我", "请", "把", "需要", "我要", "我想"):
        title = title.removeprefix(prefix)
    for suffix in ("写完", "做完", "完成", "一下", "之前", "，", "。", " "):
        title = title.removesuffix(suffix)
    return title.strip("，。 ")


def _split_segments(goal: str) -> list[str]:
    parts = re.split(r"[，,；;。\n]|并且|然后|还有", goal)
    segments = []
    for part in (item.strip() for item in parts):
        if not part:
            continue
        # "每天最多两小时""别占用周四下午"是限制条件，不是任务
        if CONSTRAINT_PATTERN.match(part) or workload.is_duration(part):
            continue
        segments.append(part)
    return segments


class MockProvider:
    mode = "mock"

    def json(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        purpose: str = "",
        context: dict | None = None,
    ) -> LLMResult:
        context = context or {}
        if purpose == "router":
            data = self._router(context)
        elif purpose == "planner":
            data = self._planner(context)
        elif purpose == "narrator":
            data = self._narrator(context)
        else:
            data = {}

        validated = schema.model_validate(data)  # mock 也必须过契约校验
        text = validated.model_dump_json()
        return LLMResult(
            data=validated.model_dump(mode="json"),
            text=text,
            mode="mock",
            prompt_tokens=math.ceil((len(system) + len(user)) / 2),
            completion_tokens=math.ceil(len(text) / 2),
            extra={"purpose": purpose, "model": "mock"},
        )

    # ---------- 三个角色的"假输出" ----------
    def _router(self, context: dict) -> dict:
        goal = context.get("goal", "")
        if any(
            word in goal
            for word in ("太满", "调整", "太紧", "别排", "重新", "取消", "删掉", "删除", "不要")
        ):
            return {"intent": "replan", "reason": "用户在对上一版计划提意见"}
        if any(word in goal for word in ("你好", "在吗", "hello", "hi", "嗨")):
            return {"intent": "chat", "reason": "用户在打招呼"}
        if any(
            word in goal
            for word in (
                "哪些课",
                "什么课",
                "有没有课",
                "几点下课",
                "什么安排",
                "哪些安排",
                "下一班",
                "几班",
                "有没有空",
                "空闲时间",
            )
        ):
            return {"intent": "query", "reason": "用户在问日程情况"}
        # "能帮我安排一下吗" 虽然是问句，但本质是排程请求；
        # 先看有没有明确的动作词，再退回"问号结尾=query"的兜底。
        if any(
            word in goal
            for word in (
                "安排",
                "规划",
                "排一下",
                "帮我",
                "写",
                "复习",
                "准备",
                "完成",
                "做完",
                "刷",
                "整理",
            )
        ):
            return {"intent": "plan", "reason": "用户在描述要安排的事情"}
        if goal.strip().endswith(("吗", "什么", "怎么样", "哪些")):
            return {"intent": "query", "reason": "用户在问日程情况"}
        return {"intent": "plan", "reason": "用户在描述要安排的事情"}

    def _planner(self, context: dict) -> dict:
        goal = context.get("goal", "")
        now = datetime.now()
        earliest_global = _extract_earliest(goal, now)
        deadline_global = None if earliest_global else _extract_deadline(goal, now)
        campus = _extract_campus(goal)
        existing = set(context.get("existing_titles", []))

        tasks = []
        for segment in _split_segments(goal):
            title = _clean_title(segment)
            if len(title) < 2:
                continue
            earliest = _extract_earliest(segment, now)
            if earliest is None and any(title in item or item in title for item in existing):
                continue
            deadline = None if earliest else _extract_deadline(segment, now)
            estimate = _estimate(segment)
            tasks.append(
                {
                    "title": title[:40],
                    "priority": 5 if deadline and deadline - now < timedelta(days=2) else 3,
                    "estimate_min": estimate,
                    "deadline": deadline.isoformat() if deadline else None,
                    "earliest_start": earliest.isoformat() if earliest else None,
                    "campus": campus,
                    "note": "（离线 mock 解析）",
                }
            )

        if not tasks and goal.strip():
            tasks.append(
                {
                    "title": _clean_title(goal)[:40] or "未命名任务",
                    "priority": 5
                    if deadline_global and deadline_global - now < timedelta(days=2)
                    else 3,
                    "estimate_min": 60,
                    "deadline": deadline_global.isoformat() if deadline_global else None,
                    "earliest_start": earliest_global.isoformat() if earliest_global else None,
                    "campus": campus,
                    "note": "（离线 mock 解析）",
                }
            )

        reply = f"识别到 {len(tasks)} 件事，开始排时间。" if tasks else "没听出要做什么。"
        return {"tasks": tasks, "reply": reply}

    def _narrator(self, context: dict) -> dict:
        items = context.get("items", [])
        conflicts = context.get("conflicts", [])
        memory = context.get("memory", [])
        total = sum(item.get("minutes", 0) for item in items)

        if not items:
            summary = "这几天没有可以排进去的空档，建议减少任务或放宽截止时间。"
        else:
            first = items[0]
            summary = (
                f"把 {len(items)} 段安排放进了接下来的几天，共 {total // 60} 小时 "
                f"{total % 60} 分钟。最早一段是 {first.get('start', '')[:16].replace('T', ' ')}"
                f" 的「{first.get('title', '')}」。所有安排都避开了课程和跨校区车程。"
            )

        warnings = [conflict.get("message", "") for conflict in conflicts][:3]
        citations = memory[:3]
        return {"summary": summary, "warnings": warnings, "citations": citations}
