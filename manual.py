"""按北京时间的周一分别保存草稿和已启用的周表，独立于 ICS 缓存。"""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from .jiaran_schedule import room_label
from .weekly_poster import event_kind, group_week


def monday(now):
    return (now.date() - timedelta(days=now.weekday())).isoformat()


def week_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"20\d\d-\d\d-\d\d", value):
        raise ValueError("周起始日期格式错误")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ValueError("周起始日期无效") from None
    if day.weekday():
        raise ValueError("请选择周一作为周起始日期")
    return value


def text(value, length, multiline=False):
    if not isinstance(value, str) or len(value) > length:
        raise ValueError(f"内容应为不超过 {length} 字的文本")
    if any(not c.isprintable() and c != "\n" and not c.isspace() for c in value):
        raise ValueError("文字包含不可用字符")
    if multiline:
        lines = value.strip().splitlines()
        if len(lines) > 3:
            raise ValueError("便签最多三行")
        return "\n".join(" ".join(line.split()) for line in lines)
    return " ".join(value.split())


def validate(plan):
    if not isinstance(plan, dict):
        raise ValueError("未收到日程表")
    days = plan.get("days")
    if not isinstance(days, list) or len(days) != 7:
        raise ValueError("周表需要七天的安排")
    result = dict(week=week_key(plan.get("week")), notice=text(plan.get("notice", ""), 80), days=[])
    for i, day in enumerate(days):
        if not isinstance(day, dict) or not isinstance(day.get("events"), list):
            raise ValueError("日期数据不完整")
        if len(day["events"]) > 8:
            raise ValueError("每天最多八场")
        style = day.get("style", "")
        if style not in ("", "grid", "ticket", "mint", "yellow"):
            raise ValueError("未知的便签样式")
        entries = []
        for ev in day["events"]:
            if not isinstance(ev, dict) or ev.get("kind") not in ("solo", "group", "interaction"):
                raise ValueError("请选择场次类型")
            clock = ev.get("time")
            if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
                raise ValueError("请填写有效的 24 小时时间")
            title = text(ev.get("title", ""), 100)
            if not title:
                raise ValueError(f"请填写周{'一二三四五六日'[i]}的场次标题")
            entries.append(dict(time=clock, kind=ev["kind"], title=title,
                                tag=text(ev.get("tag", ""), 4) or "日常",
                                room=text(ev.get("room", ""), 20)))
        result["days"].append(dict(
            events=sorted(entries, key=lambda ev: ev["time"]),
            style=style, label=text(day.get("label", ""), 8),
            note=text(day.get("note", ""), 36, multiline=True),
            banner=text(day.get("banner", ""), 24),
        ))
    return result


def from_events(week, events):
    days = []
    for items in group_week(events, datetime.fromisoformat(week)):
        entries = []
        for ev in items:
            kind = event_kind(ev)
            entries.append(dict(kind=kind, title=(ev.get("title") or "嘉然直播")[:100],
                                tag=(ev.get("tag") or "日常")[:4], time=ev["time"][11:16],
                                room="" if kind == "interaction" else room_label(ev)))
        days.append(dict(events=entries))
    return validate(dict(week=week, days=days))


def read_state(folder, week):
    path = Path(folder) / "weeks" / f"{week_key(week)}.json"
    if not path.is_file():
        return dict(revision=0, draft=None, active=None)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or type(raw.get("revision")) is not int:
        raise ValueError("手动日程文件格式错误")
    state = {"revision": raw["revision"]}
    for name in ("draft", "active"):
        plan = raw.get(name)
        state[name] = validate(plan) if plan is not None else None
        if plan is not None and plan.get("week") != week:
            raise ValueError("手动日程与文件日期不匹配")
    return state


class Conflict(ValueError):
    pass


def save_state(folder, week, action, revision, plan=None):
    """同步执行一次小文件的读改写，避免多个面板覆盖对方的更改。"""
    state = read_state(folder, week)
    if type(revision) is not int or revision != state["revision"]:
        raise Conflict("这周的日程已在其他窗口修改，请刷新后重试")
    if action == "automatic":
        state["active"] = None
    elif action in ("save", "apply"):
        draft = validate(plan)
        if draft["week"] != week:
            raise ValueError("草稿周次不匹配")
        state["draft"] = draft
        if action == "apply":
            state["active"] = draft
    else:
        raise ValueError("未知的操作")
    state["revision"] += 1
    path = Path(folder) / "weeks" / f"{week}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return state
