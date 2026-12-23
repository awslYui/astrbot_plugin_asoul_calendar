import asyncio
import contextlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

from .jiaran_schedule import BEIJING, TIME_FORMAT, parse_ics
from .editor_api import PLUGIN_NAME, register_editor
from .manual import merge_plan, monday, read_state
from .weekly_poster import render_week


@register(PLUGIN_NAME, "awslYui", "嘉然与枝江本周日程表", "3.2.2")
class CalendarPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.url = "https://asoul.love/calendar.ics"
        self.data_dir = "data/zhijiang_calendar"
        os.makedirs(self.data_dir, exist_ok=True)
        self.cache_path = Path(self.data_dir) / "events_all_cache.json"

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

    def _load_cache(self, *, all_members=False) -> list[dict] | None:
        path = Path(self.cache_path)
        # 首次升级时旧缓存只包含嘉然，可用于补历史，但不能冒充全员周表。
        if not path.exists() and not all_members:
            path = Path(self.data_dir) / "events_cache.json"
        try:
            with path.open(encoding="utf-8") as f:
                data = json.load(f)
        except (ValueError, OSError):
            return None
        if not isinstance(data, list):
            return None
        # 同一份全员缓存供两条指令使用，渲染周表时再筛选成员。
        now = self._now_bj()
        week = monday(now)
        return [
            ev for ev in data
            if isinstance(ev, dict)
            and all(isinstance(ev.get(k), str) for k in ("time", "uid"))
            and all(isinstance(ev.get(k, ""), str) for k in
                    ("name", "tag", "url", "title", "program", "category", "source_type"))
            and ev["time"] >= week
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
        return sorted(merged.values(), key=lambda ev: ev["time"])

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
        yield await self._weekly_result(event, all_members=False)

    @filter.command("枝江日程")
    async def cmd_zhijiang(self, event: AstrMessageEvent):
        """发送枝江全员本周直播日程。"""
        yield await self._weekly_result(event, all_members=True)

    async def _weekly_result(self, event, *, all_members):
        events = await self._fetch_and_cache()
        cached = events is None
        if cached:
            events = self._load_cache(all_members=all_members)
        now = self._now_bj()
        plan = None
        if not all_members:
            try:
                plan = read_state(self.data_dir, monday(now))["active"]
            except (OSError, ValueError) as exc:
                print(f"[zhijiang_calendar] 手动稿不可读，使用自动日历: {exc}")
            if plan is not None and events is not None:
                try:
                    plan = merge_plan(plan, events, keep_missing=cached)
                except ValueError as exc:
                    print(f"[zhijiang_calendar] 日历合并失败，保留手动稿: {exc}")
                    cached = True
        if events is None and plan is None:
            name = "枝江" if all_members else "嘉然"
            return event.plain_result(f"获取{name}日程失败，请稍后重试。")
        filename = "schedule_zhijiang.png" if all_members else "schedule_weekly.png"
        path = Path(self.data_dir) / filename
        async with self._render_lock:
            await asyncio.to_thread(render_week, events or [], now, self.font_path, path, cached,
                                    manual=plan, all_members=all_members)
        return event.image_result(str(path))
