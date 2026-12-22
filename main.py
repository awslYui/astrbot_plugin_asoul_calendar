import asyncio
import contextlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

from .jiaran_schedule import BEIJING, TIME_FORMAT, is_jiaran, parse_ics
from .editor_api import PLUGIN_NAME, register_editor
from .manual import monday, read_state
from .weekly_poster import render_week


@register(PLUGIN_NAME, "awslYui", "嘉然本周日程表", "3.1.0")
class CalendarPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.url = "https://asoul.love/calendar.ics"
        self.data_dir = "data/zhijiang_calendar"
        os.makedirs(self.data_dir, exist_ok=True)
        self.cache_path = os.path.join(self.data_dir, "events_cache.json")

        # 字体路径：优先使用插件目录下的 msyh.ttf
        font_candidates = [
            os.path.join(os.path.dirname(__file__), "msyh.ttf"),
            os.path.join(os.path.dirname(__file__), "msyh.ttc"),
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/msyhbd.ttc",
        ]
        self.font_path = None
        for fp in font_candidates:
            if os.path.exists(fp):
                self.font_path = fp
                break
        if self.font_path is None:
            raise FileNotFoundError(
                "未找到中文字体文件。请将 msyh.ttf 放置于插件目录下。\n"
                "已搜索路径: " + ", ".join(font_candidates)
            )

        self._fetch_lock = asyncio.Lock()
        self._render_lock = asyncio.Lock()
        self._update_task = None
        self._editor = None

    async def initialize(self):
        """启动缓存更新循环。"""
        self._editor = register_editor(self)
        self._update_task = asyncio.create_task(self._update_loop())

    async def terminate(self):
        """插件卸载时停止后台任务。"""
        if self._editor is not None:
            self._editor.close()
        if self._update_task:
            self._update_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._update_task

    # ==================== 自动更新 ====================

    async def _update_loop(self):
        """启动后立即更新，之后每 6 小时更新一次。"""
        while True:
            await self._fetch_and_cache()
            await asyncio.sleep(6 * 60 * 60)

    @staticmethod
    def _now_bj() -> datetime:
        return datetime.now(BEIJING).replace(tzinfo=None)

    def _load_cache(self) -> list[dict] | None:
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                data = json.load(f)
        except (ValueError, OSError):
            return None
        if not isinstance(data, list):
            return None
        # 离线升级时同样忽略旧周次和其他成员。
        now = self._now_bj()
        week = monday(now)
        return [
            ev for ev in data
            if isinstance(ev, dict)
            and all(isinstance(ev.get(k), str) for k in ("time", "uid"))
            and all(isinstance(ev.get(k, ""), str) for k in
                    ("name", "tag", "url", "title", "program", "category", "source_type"))
            and ev["time"] >= week and is_jiaran(ev)
        ]

    def _merge_with_cache(self, fresh_events: list[dict]) -> list[dict]:
        now = self._now_bj()
        week_start = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # 同 UID 的人员变更优先于旧记录，未再次出现的未来场次视为已取消。
        merged = {ev["uid"]: ev for ev in fresh_events}
        for ev in self._load_cache() or []:
            try:
                event_time = datetime.strptime(ev["time"], TIME_FORMAT)
            except ValueError:
                continue
            if week_start <= event_time < now:
                merged.setdefault(ev["uid"], ev)
        return sorted((ev for ev in merged.values() if is_jiaran(ev)),
                      key=lambda ev: ev["time"])

    async def _fetch_and_cache(self) -> list[dict] | None:
        async with self._fetch_lock:
            try:
                async with httpx.AsyncClient(follow_redirects=True) as client:
                    resp = await client.get(
                        self.url, timeout=15,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; AstrBot calendar)"},
                    )
                    resp.raise_for_status()
                events = self._merge_with_cache(parse_ics(resp.text))
                temp_path = str(self.cache_path) + ".tmp"
                with open(temp_path, "w", encoding="utf-8") as f:
                    json.dump(events, f, ensure_ascii=False, indent=2)
                os.replace(temp_path, self.cache_path)
                return events
            except (httpx.HTTPError, ValueError, OSError) as exc:
                print(f"[zhijiang_calendar] 获取日程失败: {exc}")
                return None

    @filter.command("日程表")
    async def cmd_weekly(self, event: AstrMessageEvent):
        """发送嘉然本周日程表。"""
        path = Path(self.data_dir) / "schedule_weekly.png"
        now = self._now_bj()
        try:
            active = read_state(self.data_dir, monday(now))["active"]
        except (OSError, ValueError) as exc:
            print(f"[zhijiang_calendar] 手动稿不可读，使用自动日历: {exc}")
            active = None
        if active is not None:
            async with self._render_lock:
                await asyncio.to_thread(render_week, [], now, self.font_path, path, manual=active)
            yield event.image_result(str(path))
            return
        events = await self._fetch_and_cache()
        cached = events is None
        if cached:
            events = self._load_cache()
        if events is None:
            yield event.plain_result("获取嘉然日程失败，请稍后重试。")
            return

        async with self._render_lock:
            await asyncio.to_thread(render_week, events, self._now_bj(), self.font_path, path, cached)
        yield event.image_result(str(path))
