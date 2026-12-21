"""asoul.love 直播日历。时间均以北京时间写入原有 JSON 缓存。"""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

BEIJING = timezone(timedelta(hours=8))
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
ROOM = "22637261"
MEMBERS = {"嘉然": ROOM, "贝拉": "22632424", "乃琳": "22625027",
           "心宜": "30849777", "思诺": "30858592", "向晚": "22625025"}
DIANA = re.compile(r"嘉然|\bdiana\b", re.I)
GROUP = re.compile(r"团播|团体|全员|多人|双人|双播|联动|合播|A-?SOUL", re.I)


def _room(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.hostname == "live.bilibili.com" or url.isdigit():
        return parts.path.strip("/").split("/")[0]
    return ""


def is_jiaran(event: dict) -> bool:
    """优先按参加成员筛选。标题、动态链接中的人名不代表参演。"""
    name = event.get("name") or ""
    if DIANA.search(name):
        return True
    if any(member in name for member in MEMBERS) or GROUP.search(name + event.get("tag", "")):
        return False
    # 兼容缺少成员字段的旧缓存。其他成员的 UID 不用房间号覆盖。
    uid = event.get("uid", "")
    if match := re.search(r"-([a-z]+)@asoul\.love$", uid, re.I):
        return match[1].lower() == "diana"
    return _room(event.get("url") or "") == ROOM


def is_group(event: dict) -> bool:
    name = event.get("name", "")
    return bool(GROUP.search(name + event.get("tag", ""))) or any(
        member != "嘉然" and member in name for member in MEMBERS
    )


def room_label(event: dict) -> str:
    room = _room(event.get("url") or "")
    if not is_group(event) and room in ("", ROOM):
        return "嘉然直播"
    for member, number in MEMBERS.items():
        if number == room:
            return member + "直播间"
    return "多人联播" if is_group(event) else "嘉然直播"


def _fields(block: str) -> dict:
    fields = {}
    for line in block.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            key = key.split(";", 1)[0].upper()
            fields[key] = re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], value.strip())
    return fields


def _details(summary: str, description: str) -> tuple[str, str, str]:
    # 例如「【突击】嘉然突击: 【突击】三角洲亲子游！」和「【单人日常】嘉然直播」。
    tag_match = re.match(r"^【([^】]+)】\s*", summary)
    raw_tag = tag_match[1] if tag_match else ""
    text = summary[tag_match.end():] if tag_match else summary
    parts = re.split(r"[:：]", text, maxsplit=1)
    label = parts[0].strip()
    title = parts[1] if len(parts) == 2 else ""
    category, pipe, people = description.partition("\n")[0].partition("|")
    if pipe and people.strip():
        name = people.strip()
        raw_tag = raw_tag or category.strip()
    else:
        name = label if len(parts) == 2 else ""
    # 某些联动的 DESCRIPTION 只写了房主，节目名的成员前缀也可列出嘉然。
    if re.match(r"^(?:嘉然|贝拉|乃琳|心宜|思诺|向晚|Diana)", label, re.I):
        if not name or (DIANA.search(label) and GROUP.search(raw_tag) and not DIANA.search(name)):
            name = label
    tag = next((t for t in ("翻牌", "突击", "3D", "2D", "双人", "团播", "节目")
                if t in raw_tag), "日常")
    if len(parts) == 1 and not re.fullmatch(r"(?:嘉然|Diana)(?:直播|突击|日常)?", label, re.I):
        title = label
    title = title.strip().removeprefix(f"【{raw_tag}】").removeprefix(f"【{tag}】").strip()
    if not title and tag == "日常":
        title = "日常直播"
    return tag, name, " ".join(title.split()) or f"{tag}直播"


def parse_ics(text: str) -> list[dict]:
    """展开 ICS 折行，读入所有 UID，合并历史后再筛选嘉然。"""
    text = re.sub(r"\r?\n[ \t]", "", text.lstrip("\ufeff"))
    if not text.startswith("BEGIN:VCALENDAR") or "END:VCALENDAR" not in text:
        raise ValueError("日历响应不完整")
    events = {}
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        fields = _fields(block)
        uid = fields.get("UID")
        if not uid or not fields.get("SUMMARY") or fields.get("STATUS") == "CANCELLED":
            continue
        start = fields.get("DTSTART", "")
        try:
            dt = datetime.strptime(start.removesuffix("Z"), "%Y%m%dT%H%M%S")
            if start.endswith("Z"):
                dt += timedelta(hours=8)
        except ValueError:
            continue
        tag, name, title = _details(fields["SUMMARY"], fields.get("DESCRIPTION", ""))
        events[uid] = dict(uid=uid, time=dt.strftime(TIME_FORMAT), tag=tag,
                           name=name, title=title, url=fields.get("URL", ""))
    return sorted(events.values(), key=lambda ev: ev["time"])
