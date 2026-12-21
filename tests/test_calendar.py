import asyncio
import importlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image

# 允许在未安装 AstrBot 的开发环境里验证插件入口及其命令返回值。
ROOT = Path(__file__).resolve().parents[1]
package = ModuleType("calendar_under_test")
package.__path__ = [str(ROOT)]
api = ModuleType("astrbot.api.event")
api.AstrMessageEvent = object
api.filter = SimpleNamespace(command=lambda _: lambda f: f)
star = ModuleType("astrbot.api.star")
star.Context = star.Star = object
star.register = lambda *args: lambda cls: cls
with patch.dict(sys.modules, {
    "calendar_under_test": package, "astrbot": ModuleType("astrbot"),
    "astrbot.api": ModuleType("astrbot.api"), "astrbot.api.event": api,
    "astrbot.api.star": star,
}):
    plugin = importlib.import_module("calendar_under_test.main")
    schedule = importlib.import_module("calendar_under_test.jiaran_schedule")
    poster = importlib.import_module("calendar_under_test.weekly_poster")


def event(uid, time, name="嘉然", title="开播啦"):
    return dict(uid=uid, time=time, name=name, title=title,
                url="https://live.bilibili.com/22637261", tag="日常")


def ics(summary, desc="", uid="x", start="20261222T110000Z"):
    return "\r\n".join([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", f"UID:{uid}", f"DTSTART:{start}",
        f"SUMMARY:{summary}", f"DESCRIPTION:{desc}", "END:VEVENT", "END:VCALENDAR"
    ])


class SourceTests(unittest.TestCase):
    def test_source_format(self):
        data = ics("【突击】嘉然突击: 【突击】三角洲\r\n 亲子游！", r"突击 | 嘉然\n\n直播间：…")
        ev, = schedule.parse_ics(data)
        self.assertTrue(schedule.is_jiaran(ev))
        self.assertEqual(ev["time"], "2026-12-22 19:00:00")
        self.assertEqual(ev["title"], "三角洲亲子游！")
        self.assertEqual(ev["tag"], "突击")
        self.assertFalse(schedule.is_group(ev))

    def test_unlabelled_and_group(self):
        solo, = schedule.parse_ics(ics("【单人日常】嘉然直播"))
        self.assertTrue(schedule.is_jiaran(solo))
        self.assertEqual(solo["title"], "日常直播")
        pair, = schedule.parse_ics(ics("【双人节目】游戏厅", "双人节目 | 乃琳 嘉然"))
        self.assertTrue(schedule.is_jiaran(pair))
        self.assertTrue(schedule.is_group(pair))
        pair["url"] = "https://live.bilibili.com/22625027?from=test"
        self.assertEqual(schedule.room_label(pair), "乃琳直播间")
        other, = schedule.parse_ics(ics("【双人节目】心宜思诺的游戏厅", "双人节目 | 心宜 思诺"))
        self.assertFalse(schedule.is_jiaran(other))

    def test_identity_beats_room_and_title(self):
        self.assertFalse(schedule.is_jiaran(event("x", "", "乃琳", "聊聊嘉然")))
        self.assertFalse(schedule.is_jiaran(event("x", "", "A-SOUL")))
        self.assertFalse(schedule.is_jiaran(event("x-eileen@asoul.love", "", "")))
        self.assertTrue(schedule.is_jiaran(event("x-diana@asoul.love", "", "")))
        self.assertTrue(schedule.is_jiaran(event("x", "", "")))
        self.assertFalse(schedule.is_jiaran(dict(url="https://live.bilibili.com/226372610")))
        self.assertFalse(schedule.is_jiaran(dict(url="https://example.com/?r=22637261")))

    def test_invalid_response_and_cancellation(self):
        with self.assertRaises(ValueError):
            schedule.parse_ics("<html>failed</html>")
        self.assertEqual(schedule.parse_ics(ics("嘉然直播").replace(
            "END:VEVENT", "STATUS:CANCELLED\r\nEND:VEVENT")), [])


class CalendarTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.p = plugin.CalendarPlugin.__new__(plugin.CalendarPlugin)
        self.p._render_lock = asyncio.Lock()
        self.p._now_bj = lambda: datetime(2027, 1, 1, 12)
        self.p.font_path = str(ROOT / "msyh.ttf")
        self.p.data_dir = temp.name
        self.p.cache_path = self.out / "events_cache.json"
        self.history = [event("old", "2026-12-27 20:00:00"),
                        event("past", "2026-12-29 20:00:00"),
                        event("other", "2026-12-30 17:00:00", "贝拉"),
                        event("future", "2027-01-02 21:00:00")]
        self.p.cache_path.write_text(json.dumps(self.history), encoding="utf-8")

    def test_cache_rollover_and_changes(self):
        latest = event("new", "2027-01-02 20:00:00")
        self.assertEqual(self.p._merge_with_cache([latest]), [self.history[1], latest])
        moved = event("past", "2026-12-29 20:00:00", "乃琳")
        self.assertEqual(self.p._merge_with_cache([moved]), [])

    def test_date_filter_and_reminder(self):
        days = poster.group_week(self.history, datetime(2026, 12, 28))
        self.assertEqual(list(map(len, days)), [0, 1, 0, 0, 0, 1, 0])
        self.assertIn("周六 21:00", poster.notice(self.history, self.p._now_bj(), False))
        self.assertIn("暂无", poster.notice([], self.p._now_bj(), False))

    def test_command_cache_fallback(self):
        self.p._fetch_and_cache = AsyncMock(return_value=None)
        msg = SimpleNamespace(image_result=lambda path: path, plain_result=lambda s: s)

        async def call():
            return [result async for result in self.p.cmd_weekly(msg)]

        with patch.object(plugin, "render_week") as render:
            self.assertEqual(asyncio.run(call()), [str(self.out / "schedule_weekly.png")])
            self.assertEqual(render.call_args.args[0], [self.history[1], self.history[3]])
            self.assertTrue(render.call_args.args[-1])
            self.p.cache_path.write_text("null", encoding="utf-8")
            self.assertIn("失败", asyncio.run(call())[0])

    def test_empty_and_busy_poster(self):
        busy = [event(str(i), f"2027-01-03 {i+10}:00:00", title="中英文 mixed " * 20)
                for i in range(4)]
        for events, height in (([], 1608), (busy, 1996)):
            path = self.out / "week.png"
            poster.render_week(events, self.p._now_bj(), self.p.font_path, path)
            with Image.open(path) as image:
                self.assertEqual(image.mode, "RGB")
                self.assertEqual(image.size, (2560, height))
                image.verify()
