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


def _entry(ev, i):
    if not isinstance(ev, dict) or ev.get("kind") not in ("solo", "group", "interaction"):
        raise ValueError("请选择场次类型")
    clock = ev.get("time")
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
        raise ValueError("请填写有效的 24 小时时间")
    title = text(ev.get("title", ""), 100)
    if not title:
        raise ValueError(f"请填写周{'一二三四五六日'[i]}的场次标题")
    return dict(time=clock, kind=ev["kind"], title=title,
                tag=text(ev.get("tag", ""), 4) or "日常", room=text(ev.get("room", ""), 20))


def validate(plan):
    if not isinstance(plan, dict):
        raise ValueError("未收到日程表")
    days = plan.get("days")
    if not isinstance(days, list) or len(days) != 7:
        raise ValueError("周表需要七天的安排")
    result = dict(week=week_key(plan.get("week")), notice=text(plan.get("notice", ""), 80), days=[])
    # sources 保留编辑前的自动记录。被删除的场次仍在这里，可与新加播区分。
    sources = plan.get("sources", {})
    if not isinstance(sources, dict) or len(sources) > 256:
        raise ValueError("自动场次记录无效")
    result["sources"] = {}
    for uid, source in sources.items():
        index = source.get("day") if isinstance(source, dict) else None
        if not uid or text(uid, 512) != uid or type(index) is not int or not 0 <= index < 7:
            raise ValueError("自动场次标识无效")
        result["sources"][uid] = dict(_entry(source, index), day=index)
    linked = set()
    for i, day in enumerate(days):
        if not isinstance(day, dict) or not isinstance(day.get("events"), list):
            raise ValueError("日期数据不完整")
        if sum(isinstance(ev, dict) and not ev.get("uid") for ev in day["events"]) > 8:
            raise ValueError("每天最多手动添加八场")
        if len(day["events"]) > 24:
            raise ValueError("当天场次过多")
        style = day.get("style", "")
        if style not in ("", "grid", "ticket", "mint", "yellow"):
            raise ValueError("未知的便签样式")
        entries = []
        for ev in day["events"]:
            entry = _entry(ev, i)
            if "uid" in ev:
                uid = ev["uid"]
                if not isinstance(uid, str) or uid not in sources or uid in linked:
                    raise ValueError("场次标识重复或无效")
                linked.add(uid)
                entry["uid"] = uid
            entries.append(entry)
        result["days"].append(dict(
            events=sorted(entries, key=lambda ev: ev["time"]),
            style=style, label=text(day.get("label", ""), 8),
            note=text(day.get("note", ""), 36, multiline=True),
            banner=text(day.get("banner", ""), 24),
        ))
    return result


def from_events(week, events):
    days = []
    sources = {}
    for i, items in enumerate(group_week(events, datetime.fromisoformat(week))):
        entries = []
        for ev in items:
            kind = event_kind(ev)
            entry = dict(kind=kind, title=(ev.get("title") or "嘉然直播")[:100],
                         tag=(ev.get("tag") or "日常")[:4], time=ev["time"][11:16],
                         room="" if kind == "interaction" else room_label(ev))
            uid = ev["uid"]
            sources[uid] = dict(entry, day=i)
            entries.append(dict(entry, uid=uid))
        days.append(dict(events=entries))
    return validate(dict(week=week, days=days, sources=sources))


def _match_sources(previous, current):
    """先匹配 UID。asoul.love 改期时可能改变 UID，仅接受双方唯一的候选。"""
    matches = {uid: uid for uid in previous.keys() & current.keys()}
    for fields in (("day", "kind", "title"), ("day", "kind", "time"), ("kind", "title", "room")):
        def key(row):
            return tuple(row[k] for k in fields)

        old = {}
        new = {}
        for uid in previous.keys() - matches.keys():
            old.setdefault(key(previous[uid]), []).append(uid)
        for uid in current.keys() - set(matches.values()):
            new.setdefault(key(current[uid]), []).append(uid)
        for group in old.keys() & new.keys():
            if len(old[group]) == len(new[group]) == 1:
                source = previous[old[group][0]]
                if "day" not in fields and source["title"] in ("日常直播", "嘉然直播"):
                    continue
                matches[old[group][0]] = new[group][0]
    return matches


def merge_plan(plan, events, *, keep_missing=False):
    """按字段合并已编辑周表和新日历。只构造新的预览，不回写草稿和已应用版本。"""
    previous = plan.get("sources", {})
    current = from_events(plan["week"], events)["sources"]
    matches = _match_sources(previous, current)
    sources = dict(current)
    days = [dict(day, events=[]) for day in plan["days"]]
    unlinked = []
    remaining = current.keys() - set(matches.values())
    for i, day in enumerate(plan["days"]):
        for entry in day["events"]:
            uid = entry.get("uid")
            if not uid:
                # 用户新增的场次和 3.1 旧稿没有来源标识，始终保留。
                days[i]["events"].append(dict(entry))
                unlinked.append((i, entry))
                continue
            original = previous[uid]
            changes = {key: value for key, value in dict(entry, day=i).items()
                       if key != "uid" and value != original[key]}
            if uid in matches:
                new_id = matches[uid]
                updated = dict(current[new_id], **changes, uid=new_id)
                days[updated.pop("day")]["events"].append(updated)
            elif changes or keep_missing:
                sources[uid] = original
                days[i]["events"].append(dict(entry))

    # 源里暂时消失的手动删除项仍需记住。匹配上的删除项已经在 current 中。
    linked = {ev.get("uid") for day in plan["days"] for ev in day["events"]}
    for uid in previous.keys() - linked - matches.keys():
        sources[uid] = previous[uid]
    # 手填预告和旧稿可能与新日历重合。逐场配对，保留同一时刻的不同类型活动。
    for field in ("time", "title"):
        for i, entry in unlinked[:]:
            candidates = [uid for uid in remaining if current[uid]["day"] == i
                          and current[uid]["kind"] == entry["kind"]
                          and current[uid][field] == entry[field]]
            if len(candidates) == 1:
                uid = candidates[0]
                remaining.remove(uid)
                sources.pop(uid)
                unlinked.remove((i, entry))
    for uid, row in current.items():
        if uid in remaining:
            entry = dict(row, uid=uid)
            days[entry.pop("day")]["events"].append(entry)
    for day in days:
        day["events"].sort(key=lambda entry: entry["time"])
    return dict(plan, days=days, sources=sources)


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
