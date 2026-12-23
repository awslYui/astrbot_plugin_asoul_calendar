"""asoul.love 直播日历。时间均以北京时间写入原有 JSON 缓存。"""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

BEIJING = timezone(timedelta(hours=8))
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
ROOM = "22637261"
MEMBERS = {"嘉然": ROOM, "贝拉": "22632424", "乃琳": "22625027",
           "心宜": "30849777", "思诺": "30858592", "向晚": "22625025"}
ROOM_HOSTS = {room: name for name, room in MEMBERS.items()}
DIANA = re.compile(r"嘉然|\bdiana\b", re.I)
GROUP = re.compile(r"团播|团体|全员|多人|双人|双播|联动|合播|A-?SOUL", re.I)
TEAM = re.compile(r"团播|团体|全员|全团|团综|团庆|团周年|全体(?:成员|直播|节目)")
BRAND = re.compile(r"A[\s-]?SOUL", re.I)
ANNIVERSARY = re.compile(r"周年|anniversary", re.I)
PERSONAL = re.compile(r"(?:嘉然|贝拉|乃琳|心宜|思诺|向晚|个人|单人)"
                      r"(?:的|直播|出道|生日|纪念|\s|[0-9一二三四五六七八九十])*周年")
ANNIVERSARY_TITLE = re.compile(r"^(?:出道)?[0-9一二三四五六七八九十]*周年|^anniversary", re.I)
TEAM_SHOW = re.compile(r"周年|anniversary|纪念|演唱会|直播|节目|演出|团庆|团播", re.I)


def team_event(event: dict) -> bool:
    """节目可能只列承办人。成员个人周年、无关游戏周年不据此推断全团出演。"""
    name = (event.get("name") or "").strip()
    label = event.get("program", "").lstrip("【「 ")
    title = event.get("title", "").lstrip("【「 ")
    category = " ".join(event.get(k, "") for k in ("category", "source_type", "tag"))
    if TEAM.search(category) or TEAM.search(name) or BRAND.search(name):
        return True
    if BRAND.search(category) or BRAND.fullmatch(label):
        return True
    for heading in (label, title):
        if TEAM.match(heading) or (BRAND.match(heading) and TEAM_SHOW.search(heading)):
            return True
    if re.search(r"双人|双播|单人|个人", category) or PERSONAL.search(label) or PERSONAL.search(title):
        return False
    # 「【节目】六周年纪念直播」在 ICS 中只有房主乃琳，节目标签不能丢。
    return bool(ANNIVERSARY.search(category) or ANNIVERSARY_TITLE.match(name)
                or ANNIVERSARY_TITLE.match(label) or ANNIVERSARY_TITLE.match(title))


def _room(url: str) -> str:
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.hostname == "live.bilibili.com" or url.isdigit():
        path = parts.path.strip("/").removeprefix("blanc/")
        number = path.split("/")[0]
        return number if number.isdigit() else ""
    return ""


def room_host(event: dict) -> str:
    """只按实际房号对应房主，参演名单及活动类型不参与配色。"""
    return ROOM_HOSTS.get(_room(event.get("url") or ""), "")


def is_jiaran(event: dict) -> bool:
    """收录嘉然及团体节目，标题或动态链接中提到嘉然不代表参演。"""
    name = event.get("name") or ""
    if DIANA.search(name) or team_event(event):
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
    labels = " ".join(event.get(k, "") for k in ("tag", "category", "source_type"))
    return (team_event(event) or bool(GROUP.search(name + " " + labels))
            or sum(member in name for member in MEMBERS) > 1)


def cast_label(event: dict) -> str:
    """全员表展示参演人，团队节目同时注明承办直播间。"""
    name = event.get("name", "").strip()
    host = room_host(event)
    if team_event(event):
        return "A-SOUL" + (f" · {host}直播间" if host else "")
    members = [member for member in MEMBERS if member in name]
    if members:
        return " × ".join(members)
    return name or host or "枝江"


def room_label(event: dict) -> str:
    room = _room(event.get("url") or "")
    if not is_group(event) and room in ("", ROOM):
        return "嘉然直播"
    if room in ROOM_HOSTS:
        return ROOM_HOSTS[room] + "直播间"
    return "多人联播" if is_group(event) else "嘉然直播"


def _fields(block: str) -> dict:
    fields = {}
    for line in block.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            key = key.split(";", 1)[0].upper()
            fields[key] = re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], value.strip())
    return fields


def _details(summary: str, description: str) -> dict:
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
    if title and ANNIVERSARY.search(label) and label not in title:
        title = f"【{label}】{title}"
    if not title and tag == "日常":
        title = "日常直播"
    return dict(tag=tag, name=name, title=" ".join(title.split()) or f"{tag}直播",
                program=label, category=raw_tag, source_type=category.strip() if pipe else "")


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
        desc = fields.get("DESCRIPTION", "")
        details = _details(fields["SUMMARY"], desc)
        url = fields.get("URL", "")
        if not _room(url):
            link = re.search(r"直播间\s*[:：]\s*(https?://live\.bilibili\.com/(?:blanc/)?\d+)\b", desc, re.I)
            if link:
                url = link[1]
        events[uid] = dict(uid=uid, time=dt.strftime(TIME_FORMAT),
                           url=url, **details)
    return sorted(events.values(), key=lambda ev: ev["time"])
