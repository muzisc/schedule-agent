"""从一句话中分别读取总工作量和每日上限。拆分统一交给排程引擎。"""

import re

_CN_DIGITS = {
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


def _number(value: str) -> float:
    """把 "2" / "两" / "十二" 这类写法转成数字。"""
    if value.replace(".", "", 1).isdigit():
        return float(value)
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return float(_CN_DIGITS.get(value, 0))


_DURATION = r"(\d+(?:\.\d+)?|[一二两三四五六七八九十]+|半)\s*个?(小时|分钟)"
_DAILY = re.compile(
    r"(?:每天|每日|一天|单日)\s*(?:最多|至多|不超过|只|就|限|上限为?)?\s*(?:安排|写|做|学|用)?\s*"
    + _DURATION
)
_TOTAL = re.compile(
    r"(?:总共|合计|共计|一共|总计|总时长|预计|需要|耗时|大概|大约|约|共)\s*(?:要|为|需)?\s*"
    + _DURATION
)
_DURATION_ONLY = re.compile(
    r"(?:总共|合计|共计|一共|总计|总时长|预计|需要|耗时|大概|大约|约|共)?\s*(?:要|为|需)?\s*"
    + _DURATION
)
_PART = re.compile(
    r"\s*[（(【\[]?\s*第\s*[一二三四五六七八九十\d]+\s*(?:块|段|部分|天|次)\s*[）)】\]]?$"
)


def _minutes(match):
    value = 0.5 if match[1] == "半" else _number(match[1])
    minutes = value * (60 if match[2] == "小时" else 1)
    # 规划窗口最长 14 天，超出物理上限的数字不能直接展开成海量时段。
    return round(minutes) if 1 <= minutes <= 14 * 24 * 60 else None


def daily_cap(goal: str) -> int | None:
    matches = list(_DAILY.finditer(goal))
    return _minutes(matches[-1]) if matches else None


def total_minutes(goal: str) -> int | None:
    rest = _DAILY.sub("", goal)
    match = _TOTAL.search(rest)
    if match:
        return _minutes(match)
    durations = list(re.finditer(_DURATION, rest))
    if len(durations) == 1 and _DAILY.search(goal):
        return _minutes(durations[0])
    return None


def is_duration(text: str) -> bool:
    return bool(_DURATION_ONLY.fullmatch(text.strip()))


def normalize(goal: str, drafts: list[dict]) -> list[dict]:
    """兼容模型提前拆成“第1块…第5块”的输出，避免重复切块、丢失总量。"""
    if not daily_cap(goal):
        return drafts
    groups = {}
    for draft in drafts:
        title = draft["title"].strip()
        if is_duration(title) or _DAILY.fullmatch(title):
            continue
        base = _PART.sub("", title) or title
        key = (base, draft.get("earliest_start"), draft.get("campus"))
        if key not in groups:
            groups[key] = {**draft, "title": base}
        elif title != base:
            groups[key]["estimate_min"] += draft["estimate_min"]
    result = list(groups.values())
    total = total_minutes(goal)
    if len(result) == 1 and total:
        result[0]["estimate_min"] = total
    return result
