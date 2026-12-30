"""固定日程独立于待办排程。先校验核心事件，再倒推必须的出行。"""

import re
from datetime import date, datetime, time, timedelta

from app.core.errors import AppError
from app.models.course import CalendarEvent
from app.services import planning_service as plans
from app.services import reminder_service
from app.services.planning_engine import PlannedItem, PlanResult
from app.services.planning_engine.slots import (
    at,
    commute_for_events,
    event_blocks,
    expand_courses,
)

EVENT = re.compile(
    r"考试|面试|开会|会议|答辩|看牙|就诊|复诊|参加讲座|参加培训|参加婚礼|组会"
)
QUESTION = re.compile(
    r"几点|哪天|何时|有没有|有哪些|怎么去|怎么坐|查一下|坐哪|哪班|有.{0,5}吗[？?]?$"
)
CLOCK = re.compile(
    r"(凌晨|早上|上午|中午|下午|晚上)?(\d{1,2}|[零一二两三四五六七八九十]{1,3})(?:[:：](\d{2})|点(半|\d{1,2}分?)?)"
)
DAY = re.compile(
    r"大后天|后天|明[天日]|今[天晚日]|[下本这]?(?:周|星期)([一二三四五六日天])"
)
NUMBER = r"\d+|[一二两三四五六七八九十]+"
DURATION = re.compile(rf"({NUMBER})个?(半)?(小时|分钟)(半)?")
DIGITS = dict(zip("零一二三四五六七八九两", [*range(10), 2]))


def number(text):
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, right = text.split("十", 1)
        return DIGITS.get(left, 1) * 10 + DIGITS.get(right, 0)
    return DIGITS.get(text, 0)


def is_fixed(goal):
    if not EVENT.search(goal) or re.search(
        r"取消|删除|改到|推迟|提前到|改期|不去|不参加", goal
    ):
        return False
    if QUESTION.search(goal):
        return False
    if re.search(
        r"(准备|复习|备考|确认|查询|预订|预约|整理|写).{0,8}(考试|面试|会议|答辩)|考试(复习|重点|资料)|会议(纪要|材料)|答辩(稿|材料)",
        goal,
    ):
        return False
    return not re.search(
        r"(?:点半?|分|:\d\d|：\d\d)\s*(?:之?[前后]|以后|开始复习)|截止", goal
    )


def event_date(text, today):
    absolute = re.search(
        r"(?<![:：\d])(?:(\d{4})[-年])?(\d{1,2})[-月](\d{1,2})日?(?![:：\d])", text
    )
    if absolute:
        year, month, day = absolute.groups()
        return date(int(year or today.year), int(month), int(day))
    match = DAY.search(text)
    if not match:
        return None
    token = match[0]
    if match[1]:
        weekday = "一二三四五六日".index(match[1].replace("天", "日"))
        delta = weekday - today.weekday()
        if token.startswith("下"):
            delta += 7
        elif not token.startswith(("这", "本")):
            delta %= 7
    else:
        delta = {"大后天": 3, "后天": 2, "明天": 1, "明日": 1}.get(token, 0)
    return today + timedelta(days=delta)


def planning_start(goal: str, today: date) -> date | None:
    """明确的活动日期作为起点。截止日期、多个日期和泛化请求仍从今天排。"""
    text = re.sub(r"\s+", "", goal.split("；按这些意见重排")[0])
    dates = list(DAY.finditer(text))
    absolute = re.findall(r"(?<![:：\d])(?:\d{4}[-年])?\d{1,2}[-月]\d{1,2}日?(?![:：\d])", text)
    if len(dates) + len(absolute) != 1:
        return None
    marker = dates[0][0] if dates else absolute[0]
    after = text.partition(marker)[2]
    if re.search(r"截止|最晚|期限|不晚于", text) or re.match(
        r"^(?:号|日)?(?:凌晨|上午|早上|中午|下午|晚上)?(?:[零一二两三四五六七八九十\d]+(?:点(?:半|\d+分?)?|[:：]\d+))?(?:之?前(?!往)|以内|为止)", after
    ):
        return None
    try:
        day = event_date(text, today)
    except ValueError:
        return None
    return day if day and day >= today else None


def clock(match, day, period=None):
    prefix, hour, minutes, tail = match.groups()
    hour = number(hour)
    if (prefix or period) in ("中午", "下午", "晚上", "今晚") and hour < 12:
        hour += 12
    minute = 30 if tail == "半" else int(minutes or (tail or "0").rstrip("分"))
    return datetime.combine(day, time(hour, minute))


def timing(goal, today):
    text = re.sub(r"\s+", "", goal)
    day = event_date(goal, today)
    clocks = list(CLOCK.finditer(text))
    if not day or not clocks:
        raise ValueError
    first = clocks[0]
    start = clock(first, day, "今晚" if "今晚" in text else None)
    end = None
    if len(clocks) > 1:
        if len(clocks) != 2 or not re.search(r"至|到|[-~—]|结束", text[first.end() :]):
            raise ValueError
        end = clock(clocks[1], day, first[1])
    elif decimal := re.search(r"(\d+\.\d+)个?小时", text[first.end():]):
        end = start + timedelta(minutes=round(float(decimal[1]) * 60))
    elif duration := DURATION.search(
        re.sub(
            r"提前(?:[0-9一二两三四五六七八九十]+|半)个?(?:分钟|小时)",
            "",
            text[first.end() :],
        )
    ):
        minutes = number(duration[1]) * (60 if duration[3] == "小时" else 1)
        end = start + timedelta(
            minutes=minutes + (30 if duration[2] or duration[4] else 0)
        )
    elif "半小时" in text[first.end() :] and "提前半小时" not in text:
        end = start + timedelta(minutes=30)
    if end and (end <= start or end.date() != day):
        raise ValueError
    return start, end


def answer(message, kind="clarify"):
    return {"answer_payload": {"kind": kind, "answer": message}}


def build(db, user, goal, days, *, slot=None, released_task_id=None, released_event_id=None):
    now = datetime.now()
    title = EVENT.search(goal)[0]
    if len(set(EVENT.findall(goal))) > 1 or len({m[0] for m in DAY.finditer(goal)}) > 1:
        return answer(
            "请一次确认一个固定日程，分别给出日期、时间和地点，避免混用不同场次。"
        )
    if re.search(r"(?:点半?|[:：]\s*\d{2})\s*(?:从.{0,6})?(出发|坐车|发车)", goal):
        return answer("你给出的是出发时间，请补充活动的开始时间和时长。")
    try:
        start, end = slot or timing(goal, now.date())
    except (ValueError, OverflowError):
        return answer(
            f"请注明{title}的日期、开始和结束时间，例如「明天15:30到17:00在天目湖考试」。"
        )
    window_start = start.date() if slot else planning_start(goal, now.date()) or now.date()
    if start <= now or start.date() >= window_start + timedelta(days=days):
        return answer(
            f"{start:%m月%d日 %H:%M} 已过或超出当前规划范围，请核对日期或扩大范围。"
        )
    origin = plans.parse_origin(goal)
    ctx = plans.load_context(db, user, start.date(), 1, origin_campus=origin,
                             released_event_id=released_event_id)
    home = ctx.prefs.home_campus
    campuses = [
        plans.CAMPUS_ALIASES[name]
        for name in re.findall("将军路|明故宫|天目湖|创新港", goal)
    ]
    destinations = set(campuses) - {origin}
    if len(destinations) > 1:
        return answer("请注明出发校区和目的校区，例如「从将军路去天目湖考试」。")
    target = next(iter(destinations), origin or "")
    if origin and len(campuses) == 1:
        return answer("已识别出发校区，请再注明目的校区。")
    summary = f"{start:%m月%d日 %H:%M} {target}{title}。"
    busy = expand_courses(ctx.courses, ctx.days, ctx.prefs.semester_start)
    busy.extend(event_blocks(ctx.events, ctx.days))
    busy.extend(commute_for_events(ctx.events, ctx.buses, ctx.prefs, ctx.days))
    occupied = [
        (b.start, b.end, b.title) for b in busy if b.kind not in ("sleep", "break")
    ]
    occupied.extend(
        (i.start_at, i.end_at, i.title) for i in plans.previous_active_items(db, user)
        if released_task_id is None or i.task_id != released_task_id
    )

    def conflict(left, right):
        return next((name for a, b, name in occupied if left < b and a < right), None)

    if hit := conflict(start, end or start + timedelta(minutes=1)):
        return answer(
            summary + f"与「{hit}」冲突，请先调整原日程。固定时间未移动。", "blocked"
        )
    items = []
    warnings = []
    if target and target != home:
        day = start.date()
        buffer = timedelta(
            minutes=max(ctx.prefs.buffer_min, 30 if title == "考试" else 0)
        )
        legs = [
            leg
            for leg in ctx.buses
            if leg.runs_on(day.weekday())
            and leg.from_campus == home
            and leg.to_campus == target
            and now < at(day, leg.depart) < at(day, leg.arrive) <= start - buffer
            and not conflict(at(day, leg.depart), start)
        ]
        if not legs:
            return answer(
                summary
                + f"从{home}出发，没有能按时抵达且不与已有安排冲突的校车。请核对出发校区、班次或另行安排交通。",
                "blocked",
            )
        leg = max(legs, key=lambda x: x.depart)
        route = (
            f"{leg.depart:%H:%M} 从{home}乘校车，预计 {leg.arrive:%H:%M} 抵达{target}。"
        )
        summary += route + "请提前确认班次和预约，尚未订票。"
        items.append(
            PlannedItem(
                None,
                f"校车前往{target}",
                at(day, leg.depart),
                at(day, leg.arrive),
                target,
                route,
            )
        )
        if end:
            returns = [
                bus.depart
                for bus in ctx.buses
                if bus.runs_on(day.weekday())
                and bus.from_campus == target
                and bus.to_campus == home
                and at(day, bus.depart) >= end + timedelta(minutes=ctx.prefs.buffer_min)
                and bus.arrive > bus.depart
                and not conflict(end, at(day, bus.arrive))
            ]
            warnings.append(
                f"返程可考虑 {min(returns):%H:%M} 的班车，未加入日历。"
                if returns
                else "结束后没有查到合适的返程校车，请另行安排返程。"
            )
    if not end:
        return answer(
            summary + f"请补充{title}持续多久或几点结束，确认后再写入日历。", "duration"
        )
    summary += f"预计 {end:%H:%M} 结束。"
    if title == "考试":
        warnings.append("考前请核对考场并携带考试证件。")
    items.append(
        PlannedItem(None, title, start, end, target, "固定时间，不可拆分或顺延")
    )
    return {
        "context": ctx,
        "result": PlanResult(items=items),
        "warnings": warnings,
        "snapshot": plans.snapshot(db, user, ctx),
        "explanation": summary,
        "notes": warnings,
    }


def schedule(deps, state):
    seq = deps.recorder.begin("scheduler", "锁定固定时间，核对日历与去程班车")
    result = build(deps.db, deps.user, state["goal"], deps.horizon_days)
    message = result.get("explanation") or result["answer_payload"]["answer"]
    deps.recorder.end(seq, "scheduler", message, tool_name="rules")
    return result


def confirm(db, user, plan, item_ids):
    """固定日程只追加到日历，绝不替换用户的有效待办计划。"""
    if item_ids is not None and set(item_ids) != {i.id for i in plan.items}:
        raise AppError("固定日程和必要去程需一并确认", 1415, 422)
    ctx = plans.load_context(
        db, user, plan.horizon_start, 1, origin_campus=plans.parse_origin(plan.goal),
        released_event_id=plan.metrics.get("_cancelled_event", {}).get("id"),
    )
    if (
        not plan.items
        or plan.items[0].start_at <= datetime.now()
        or plans.snapshot(db, user, ctx) != plan.metrics["_snapshot"]
    ):
        raise AppError("日程或班次已变化，或出发时间已过，请重新生成", 1411, 409)
    if plan.metrics.get("_cancelled_event"):
        plans.cancel_calendar_event(db, user, plan)
    elif plan.metrics.get("cancelled_task_ids"):
        plan.summary = plan.summary.replace("待确认取消", "已取消", 1)
        plans.cancel_for_event(db, user, plan, ctx)
    elif plan.metrics.get("replacement"):
        # 已单独确认取消，再补入固定日程后，原时段不再显示为可用。
        previous = plans.get_plan(db, user, plan.parent_plan_id)
        previous.metrics = {**previous.metrics, "freed_slot": None, "replacement": True}
        previous.summary = previous.summary.split("，其他安排")[0] + "，并" + plan.summary
    event_ids = {}
    for item in plan.items:
        kind = (
            "travel"
            if item != plan.items[-1]
            else "exam"
            if item.title == "考试"
            else "event"
        )
        event = CalendarEvent(
            user_id=user.id,
            title=item.title,
            start_at=item.start_at,
            end_at=item.end_at,
            campus=item.campus,
            type=kind,
            note=item.reason,
            is_fixed=True,
        )
        db.add(event)
        db.flush()
        event_ids[item.id] = event.id
    # 记录同一次确认生成的日程，出行与主日程共用这组 ID，不另建待办。
    plan.metrics = {**plan.metrics, "_event_ids": list(event_ids.values())}
    plan.status = "confirmed"
    count = reminder_service.create_for_plan(db, user, plan, event_ids)
    db.commit()
    return {
        "plan_id": plan.id,
        "plan": plans.plan_payload(plan),
        "created_tasks": 0,
        "reminders": count,
        "status": plan.status,
    }
