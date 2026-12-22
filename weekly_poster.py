"""嘉然周表。坐标按 1280 × 804 设计，实际以两倍分辨率输出。"""

import os
import re
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .jiaran_schedule import ROOM, TIME_FORMAT, is_group, is_jiaran, room_label

ASSETS = Path(__file__).parent
S = 2
WIDTH = 1280
ROW_HEIGHT = 325
CREAM = "#fff8ec"
PLUM = "#553448"
PINK = ("#f6acc4", "#ffedf4", "#a72852", "#ffc7d9")
PURPLE = ("#c9b6f5", "#f4efff", "#59347e", "#d8c7ff")
ORANGE = ("#ff9900", "#fff3e0", "#723c00", "#ffca77")
# 配色、短句按星期固定，避免刷新时随机跳变。
NOTES = (
    ("grid", "小然也要充充电"),
    ("ticket", "留点时间，\n听首喜欢的歌"),
    ("mint", "嘉心糖，记得喝水！"),
    ("yellow", "先吃饭，\n再想今天吃什么"),
    ("ticket", "暂停一下，去\n找点好吃的"),
    ("grid", "来一块小蛋糕吧！"),
    ("yellow", "今天宜躺平，\n忌定闹钟"),
)


def box(*coords):
    return tuple(round(v * S) for v in coords)


def layer(w, h):
    return Image.new("RGBA", box(w, h))


def stroke(draw, coords, color, width=1):
    draw.line(box(*coords), fill=color, width=round(S * width), joint="curve")


def with_shadow(base, pic, x, y, blur=6):
    pad = blur * 3
    mask = ImageOps.expand(pic.getchannel("A"), pad * S).filter(ImageFilter.GaussianBlur(blur * S))
    shadow = Image.new("RGBA", mask.size, "#220717")
    shadow.putalpha(mask.point(lambda a: a * 0.36))
    base.alpha_composite(shadow, box(x - pad + 3, y - pad + 5))
    base.alpha_composite(pic, box(x, y))


class Type:
    """同一张图复用字体，按实际像素宽度缩放。"""

    def __init__(self, font_path):
        self.font_path = str(font_path)
        self.fonts = {}

    def font(self, size):
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(self.font_path, size * S)
        return self.fonts[size]

    def text(self, d, x, y, content, size, color, *, align="center",
             limit=None, bold=1, shadow=False):
        if not content:
            return
        if limit:
            while size > 12 and self.font(size).getlength(content) > limit * S:
                size -= 1
            if self.font(size).getlength(content) > limit * S:
                while content and self.font(size).getlength(content + "…") > limit * S:
                    content = content[:-1]
                content += "…"
        font = self.font(size)
        left, top, right, bottom = font.getbbox(content)
        px, py = box(x, y)
        px -= {"left": left, "center": (left + right) // 2, "right": right}[align]
        py -= (top + bottom) // 2
        if shadow:
            d.text((px + 2, py + 4), content, font=font, fill="#452139", stroke_width=bold)
        d.text((px, py), content, font=font, fill=color, stroke_width=bold)

    def wrap(self, text, size, width, max_lines):
        font = self.font(size)
        lines, current = [], ""
        for c in text:
            if font.getlength(current + c) > width * S:
                if len(lines) + 1 == max_lines:
                    while current and font.getlength(current + "…") > width * S:
                        current = current[:-1]
                    return lines + [current + "…"]
                lines.append(current)
                current = ""
            current += c
        return lines + [current]


def backdrop(height, second_row):
    """两层共用原画，脸部锚点按原图横向 45.7%、纵向 35.8% 定位。"""
    size = box(WIDTH, height)
    try:
        with Image.open(ASSETS / "jiaran_original.png") as source:
            art = source.reduce(2)
    except OSError:
        return Image.new("RGBA", size, "#60243a")

    small = Image.new("RGBA", (320, height // 4), "#621828")
    bg = ImageOps.fit(art.crop((550, 545, 2380, 1980)), small.size, Image.Resampling.BILINEAR)
    small.alpha_composite(bg)
    small = small.filter(ImageFilter.GaussianBlur(2.6))
    tint = Image.new("RGBA", (321, 1))
    for i in range(321):
        edge = abs(i / 160 - 1)
        tint.putpixel((i, 0), (60, 6, 23, int(76 + 154 * edge**2)))
    small.alpha_composite(tint.resize(small.size))
    bg = small.resize(size, Image.Resampling.BICUBIC)

    # 仅绘制画面右下角可见的部分，左边与上边渐隐，人物保持原色。
    scale = min(1.24, (height - second_row - 46) / 326)
    face_x, face_y = 1088, height - 46 - 235 * scale
    left, top = 800, face_y - 155 * scale
    width, h = WIDTH - left, height - 46 - top
    ratio = art.width / (1150 * scale)
    sx = art.width * .457 - (face_x - left) * ratio
    sy = art.height * .358 - (face_y - top) * ratio
    visible = art.resize(box(width, h), Image.Resampling.LANCZOS,
                         box=(sx, sy, sx+width*ratio, sy+h*ratio))
    fade_x = Image.linear_gradient("L").rotate(90).resize((visible.width, 1))
    fade_y = Image.linear_gradient("L").resize((1, visible.height))
    fade_x = fade_x.point(lambda value: min(255, max(0, (value-10)*2.4)))
    fade_y = fade_y.point(lambda value: min(255, max(0, (value-8)*4.5)))
    alpha = ImageChops.multiply(visible.getchannel("A"), fade_x.resize(visible.size))
    visible.putalpha(ImageChops.multiply(alpha, fade_y.resize(visible.size)))
    bg.alpha_composite(visible, box(left, top))
    return bg


def bell(d):
    arc = "#553449"
    d.arc(box(634, 22, 654, 42), 180, 360, fill=arc, width=5)
    stroke(d, (635, 32, 635, 37, 632, 41, 656, 41, 653, 37, 653, 32), arc, 2.5)
    d.ellipse(box(642, 44, 646, 48), fill=arc)


def notice(events, now, cached):
    if not events:
        message = "本周暂无嘉然日程，等小然的新消息吧！"
    else:
        upcoming = next((ev for ev in events if ev["time"] >= now.strftime(TIME_FORMAT)), None)
        if upcoming:
            dt = datetime.strptime(upcoming["time"], TIME_FORMAT)
            day = "今天" if dt.date() == now.date() else "周" + "一二三四五六日"[dt.weekday()]
            title = upcoming.get("title") or "嘉然直播"
            message = f"下一场  {day} {dt:%H:%M}  ·  {title}"
        else:
            message = "本周暂无后续安排，嘉心糖下周见！"
    return ("缓存日程  ·  " if cached else "") + message


def frame(img, ty, start, message):
    bars = layer(WIDTH, img.height // S)
    d = ImageDraw.Draw(bars)
    height = img.height // S
    d.rectangle(box(0, 0, WIDTH, 106), fill=(46, 19, 36, 225))
    stroke(d, (0, 106, WIDTH, 106), "#b79780")
    d.rectangle(box(0, height - 46, WIDTH, height), fill=(46, 19, 36, 232))
    ty.text(d, 29, 51, "本周日程表", 50, CREAM, align="left", bold=2)
    d.arc(box(25, 81, 278, 106), 199, 337, "#ffb2bf", 5)
    d.arc(box(65, 86, 253, 101), 201, 330, "#ffb2bf", 3)
    stroke(d, (296, 31, 296, 77), "#c7ab9d")
    end = start + timedelta(days=6)
    ty.text(d, 324, 54, f"{start:%m.%d} – {end:%m.%d}", 27, "#ffdaa8", align="left")
    d.rounded_rectangle(box(610, 10, 1254, 96), radius=12*S, fill="#ffe3cf")
    bell(d)
    ty.text(d, 666, 33, "重要事项提醒", 18, PLUM, align="left")
    ty.text(d, 633, 67, ty.wrap(message, 21, 599, 1)[0], 21, PLUM, align="left")
    y = height - 23
    for x, color, label in ((37, PINK[0], "嘉然个人"), (162, PURPLE[0], "团体 / 双播"),
                            (307, ORANGE[0], "互动")):
        d.ellipse(box(x-7, y-7, x+7, y+7), fill=color)
        ty.text(d, x+16, y, label, 16, CREAM, align="left")
    ty.text(d, 1252, y, f"嘉然今天吃什么直播间   ·   {ROOM}", 16, CREAM, align="right")
    img.alpha_composite(bars)


def date_line(img, ty, x, y, day, today):
    d = ImageDraw.Draw(img)
    mid = x + (114 if today else 141)
    ty.text(d, mid-45, y, day.strftime("%m.%d"), 35, "#ffffff", shadow=True)
    ty.text(d, mid+60, y+2, "星期" + "一二三四五六日"[day.weekday()], 21, "#ffffff", shadow=True)
    if today:
        d.rounded_rectangle(box(x+218, y-14, x+279, y+15), radius=15*S, fill="#ffe4a7")
        ty.text(d, x+248, y, "今天", 17, "#863552")


def sticky_note(img, ty, x, y, index, past, options):
    style, quote = NOTES[index]
    style = options.get("style") or style
    quote = options.get("note") or quote
    colors = {
        "grid": ("#ffedf2", "#b33864", "#7f304e", 2),
        "mint": ("#e3f8ef", "#256a6b", "#2c5654", -2),
        "ticket": ("#f1e8ff", "#8051a4", "#53356c", -2),
        "yellow": ("#fff3c9", "#924d38", "#78403f", -2),
    }
    paper, accent, ink, angle = colors[style]
    note = layer(284, 225)
    d = ImageDraw.Draw(note)
    d.rounded_rectangle(box(0, 18, 283, 223), radius=(0 if style == "yellow" else 14)*S, fill=paper)
    center = 142
    if style == "grid":
        for i in range(15):
            stroke(d, (10+i*18.7, 70, 10+i*18.7, 213), "#f7c7d6", .5)
        for i in range(8):
            stroke(d, (10, 70+i*18.7, 273, 70+i*18.7), "#f7c7d6", .5)
        # 回形针
        clip = "#c45f87"
        d.rounded_rectangle(box(241, 5, 261, 52), 10*S, outline=clip, width=7)
        d.arc(box(246, 19, 256, 43), 0, 180, clip, 5)
        stroke(d, (255, 32, 255, 12), clip, 2.5)
    elif style == "mint":
        center = 155
        for i in range(8):
            d.ellipse(box(8, 29+i*25, 20, 41+i*25), fill=(0, 0, 0, 0))
        stroke(d, (32, 19, 32, 223), "#9fd3c6")
        for i in range(5):
            stroke(d, (38, 76+i*29, 273, 76+i*29), "#acd9d0")
        d.rounded_rectangle(box(203, 12, 265, 34), 4*S, fill="#70c2ad")
        for i in range(5):
            d.ellipse(box(211+i*11, 21, 215+i*11, 25), fill=paper)
        # 哑铃
        stroke(d, (42, 58, 65, 48), "#3f7984", 4)
        for dx, dy, length in ((43, 57, 4), (48, 55, 9), (58, 51, 9), (63, 49, 4)):
            stroke(d, (dx-length*.4, dy-length, dx+length*.4, dy+length), "#3f7984", 4)
    elif style == "ticket":
        d.rounded_rectangle(box(8, 26, 275, 215), radius=10*S, outline="#c59bea", width=S)
        for i in range(23):
            stroke(d, (18+i*11, 74, 24+i*11, 74), "#b489dc", 1.5)
        for pos in (0, 284):
            d.ellipse(box(pos-10, 64, pos+10, 84), fill=(0, 0, 0, 0))
        for i in range(36):
            stroke(d, (29+i*6.5, 196, 29+i*6.5, 207), "#c5abdc", (1, 3, 2, 1, 4)[i % 5])
        stroke(d, (20, 55, 20, 44, 38, 39, 38, 51), accent, 2.5)
        stroke(d, (20, 46, 38, 41), accent, 3)
        for a, b in ((16, 56), (34, 52)):
            d.ellipse(box(a-5, b-3, a+5, b+3), fill=accent)
    else:
        for i in range(13):
            d.ellipse(box(16+i*18, 23, 21+i*18, 28), fill="#e7c989")
        for i in range(5):
            stroke(d, (16, 78+i*31, 266, 78+i*31), "#ead49d")
        stroke(d, (30, 69, 30, 216), "#eca48b")
        d.polygon(box(250, 224, 284, 191, 284, 225), fill=(0, 0, 0, 0))
        d.polygon(box(250, 224, 284, 191, 250, 191), fill="#edcb83")
        d.rectangle(box(94, 4, 192, 33), fill="#f4b397")
        for i in range(8):
            stroke(d, (105+i*11.5, 7, 99+i*11.5, 30), "#ffd0b3", 4)
    if style in ("grid", "yellow"):
        d.ellipse(box(16, 40, 40, 64), fill="#bf733e")
        d.ellipse(box(23, 34, 43, 55), fill=paper)
        d.polygon(box(36, 38, 37, 42, 41, 43, 37, 45, 36, 49, 35, 45, 31, 43, 35, 42), fill="#e09128")
    label = options.get("label") or ("暂无记录" if past else "暂无日程")
    ty.text(d, 75 if style == "mint" else 53, 51, label, 16, accent, align="left")
    lines = quote.splitlines() if "\n" in quote else ty.wrap(quote, 24, 222 if style == "mint" else 244, 3)
    for n, line in enumerate(lines):
        ty.text(d, center, 133 + (n-(len(lines)-1)/2)*32, line, 24, ink,
                bold=1, limit=222 if style == "mint" else 244)
    tilted = note.rotate(angle, Image.Resampling.BICUBIC, expand=True)
    with_shadow(img, tilted, x+147-tilted.width/(2*S), y-16)


def live_card(img, ty, x, y, event, compact):
    h = 91 if compact else 162
    tag = event.get("tag") or "日常"
    kind = event.get("kind") or event_kind(event)
    strip, body, ink, dots = {"interaction": ORANGE, "group": PURPLE, "solo": PINK}[kind]
    card = layer(294, h)
    d = ImageDraw.Draw(card)
    d.rounded_rectangle(box(0, 0, 293, h-1), radius=11*S, fill=body)
    d.rounded_rectangle(box(0, 0, 85, h-1), radius=11*S, fill=strip)
    d.rectangle(box(44, 0, 85, h-1), fill=strip)
    # 半调网点从左上角逐渐放大。
    for j in range(6, h-4, 7):
        for i in range(91+(j//7%2)*3, 290, 7):
            r = .34 + 1.65 * ((i-85)/210 * j/h)**2
            d.ellipse(box(i-r, j-r, i+r, j+r), fill=dots)
    d.rounded_rectangle(box(0, 0, 293, h-1), radius=11*S, outline="#fff6ed", width=S)
    ty.text(d, 43, h*.5-(17 if compact else 21), event["time"][11:16], 23, ink, limit=76)
    cy = h*.5+(18 if compact else 22)
    hot = tag == "突击"
    d.rounded_rectangle(box(16, cy-13, 70, cy+13), radius=13*S, fill=ink if hot else CREAM)
    ty.text(d, 43, cy, tag, 16, CREAM if hot else ink, limit=48)
    title = event.get("title") or "嘉然直播"
    sub = event.get("room", "" if kind == "interaction" else room_label(event))
    size = 22 if compact else 25
    # ICS 的节目名前缀放在单独一行，避免把「直播】」拆到下一行。
    prefix = re.fullmatch(r"【([^】]{1,8})】\s*(.+)", title)
    if prefix:
        size = 17 if compact else 22
        lines = [prefix[1], *ty.wrap(prefix[2], size, 190, 1 if compact else 2)]
    else:
        while size > (17 if compact else 20) and ty.font(size).getlength(title) > 192*S:
            if ty.font(size).getlength(title) > 220*S and not compact:
                break
            size -= 1
        lines = ty.wrap(title, size, 190, 2 if compact else 3)
    gap = size + 5
    mid = h/2 - ((12 if compact else 17) if sub else 0)
    for i, line in enumerate(lines):
        ty.text(d, 189, mid+(i-(len(lines)-1)/2)*gap, line, size, ink, bold=1)
    if sub:
        ty.text(d, 189, mid+(len(lines)-1)/2*gap + (25 if compact else 37),
                sub, 16 if compact else 18, PLUM, limit=185)
    with_shadow(img, card, x, y, blur=4)


def event_kind(ev):
    if ev.get("tag") == "翻牌":
        return "interaction"
    return "group" if is_group(ev) else "solo"


def group_week(events, start):
    days = [[] for _ in range(7)]
    for ev in events:
        if not is_jiaran(ev):
            continue
        try:
            dt = datetime.strptime(ev["time"], TIME_FORMAT)
        except (KeyError, ValueError, TypeError):
            continue
        offset = (dt.date() - start.date()).days
        if 0 <= offset < 7:
            days[offset].append(ev)
    for day in days:
        day.sort(key=lambda e: e["time"])
    return days


def render_week(events, now, font_path, path, cached=False, *, manual=None):
    start = now - timedelta(days=now.weekday())
    options = [{} for _ in range(7)]
    if manual is None:
        days = group_week(events, start)
    else:
        start = datetime.fromisoformat(manual["week"])
        options = manual["days"]
        days = []
        for i, config in enumerate(options):
            date = (start + timedelta(days=i)).date()
            days.append([dict(ev, time=f"{date} {ev['time']}:00") for ev in config["events"]])
    heights = [ROW_HEIGHT + 97 * max(0, max(map(len, row))-2)
               for row in (days[:4], days[4:])]
    img = backdrop(154 + sum(heights), 107 + heights[0])
    ty = Type(font_path)
    message = (manual or {}).get("notice") or notice([ev for day in days for ev in day], now, cached)
    frame(img, ty, start, message)
    for i, entries in enumerate(days):
        day = start + timedelta(days=i)
        x = 26 + (i % 4)*311.5
        top = 107 + (heights[0] if i >= 4 else 0)
        date_line(img, ty, x, top+37, day, day.date() == now.date())
        if not entries:
            sticky_note(img, ty, x, top+74, i, day.date() < now.date(), options[i])
            continue
        first = entries[0]
        if all(ev["time"] < now.strftime(TIME_FORMAT) for ev in entries):
            banner = "今日安排" if day.date() == now.date() else "本日回顾"
        elif len(entries) > 1:
            banner = f"今天有 {len(entries)} 场安排" if day.date() == now.date() else f"这天有 {len(entries)} 场安排"
        elif (first.get("kind") or event_kind(first)) == "group":
            banner = "和小伙伴们一起！"
        elif first.get("tag") == "突击":
            banner = "突击！嘉心糖集合"
        else:
            banner = "和小然约好啦！"
        ribbon = layer(294, 43)
        d = ImageDraw.Draw(ribbon)
        d.rounded_rectangle(box(0, 0, 293.5, 42), 9*S, fill=(51, 17, 38, 155))
        ty.text(d, 147, 21, options[i].get("banner") or banner, 19, CREAM, limit=276)
        img.alpha_composite(ribbon, box(x, top+72))
        for k, ev in enumerate(entries):
            live_card(img, ty, x, top+121+97*k, ev, len(entries) > 1)
    if path is None:
        output = BytesIO()
        img.convert("RGB").save(output, "PNG", compress_level=4)
        return output.getvalue()
    # 同时有多位用户查询时，避免共用同一个临时文件。
    with NamedTemporaryFile(dir=Path(path).parent, suffix=".png", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        img.convert("RGB").save(tmp_path, compress_level=4)
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
