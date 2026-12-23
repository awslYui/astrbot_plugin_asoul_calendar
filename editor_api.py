"""AstrBot Plugin View 端点，仅供当前管理面板管理员使用。"""

import asyncio
import base64
import logging
import secrets
from collections import OrderedDict
from functools import wraps
from io import BytesIO
from time import monotonic

from PIL import Image

from .manual import Conflict, from_events, merge_plan, monday, read_state, save_state, validate, week_key
from .weekly_poster import NOTES, render_week

PLUGIN_NAME = "astrbot_plugin_zhijiang_calendar"
log = logging.getLogger(__name__)


def endpoint(func):
    @wraps(func)
    async def handler(self):
        web = self.web
        if not self.active:
            return web.error_response("插件已重载，请刷新页面", status_code=503)
        try:
            username = web.request.username
            admin = self.plugin.context.get_config().get("dashboard", {}).get("username")
            if not username or username != admin:
                return web.error_response("仅 AstrBot 面板管理员可使用日程编辑器", status_code=403)
            result = await func(self)
            if isinstance(result, dict):
                return web.json_response(result)
            return result
        except Conflict as exc:
            return web.error_response(str(exc), status_code=409)
        except ValueError as exc:
            return web.error_response(str(exc), status_code=400)
        except Exception:
            log.exception("嘉然日程编辑器请求失败")
            return web.error_response("操作失败，请查看插件日志", status_code=500)
    return handler


def preview_data(plan, now, font):
    png = render_week([], now, font, None, manual=plan)
    with Image.open(BytesIO(png)) as image:
        width, height = image.size
        image.thumbnail((1600, 1800), Image.Resampling.LANCZOS)
        thumbnail = BytesIO()
        image.save(thumbnail, "JPEG", quality=91)
    return png, dict(image=base64.b64encode(thumbnail.getvalue()).decode("ascii"),
                     width=width, height=height)


class Editor:
    def __init__(self, plugin, web):
        self.web = web
        self.plugin = plugin
        self.active = True
        self.exports = OrderedDict()

    def register(self):
        for name, method in (("state", "GET"), ("refresh", "POST"), ("update", "POST"),
                             ("preview", "POST"), ("download", "GET")):
            self.plugin.context.register_web_api(
                f"/{PLUGIN_NAME}/editor/{name}", getattr(self, name),
                [method], f"嘉然日程编辑器 {name}",
            )

    def close(self):
        self.active = False
        self.exports.clear()
        registry = getattr(self.plugin.context, "registered_web_apis", None)
        if isinstance(registry, list):
            registry[:] = [row for row in registry if getattr(row[1], "__self__", None) is not self]

    async def payload(self):
        if len(await self.web.request.body()) > 96 * 1024:
            raise ValueError("日程数据过大")
        data = await self.web.request.json(default=None)
        if not isinstance(data, dict):
            raise ValueError("请提交有效的日程数据")
        return data

    @endpoint
    async def state(self):
        now = self.plugin._now_bj()
        week = week_key(self.web.request.query.get("week") or monday(now))
        state = read_state(self.plugin.data_dir, week)
        draft = state["draft"]
        cached = self.plugin._load_cache()
        plan = draft or from_events(week, cached or [])
        if draft and cached is not None and week >= monday(now):
            plan = merge_plan(draft, cached)
        return dict(plan=plan, today=now.date().isoformat(), revision=state["revision"],
                    active=state["active"] is not None,
                    applied=state["active"] is not None and state["active"] == draft, notes=NOTES)

    @endpoint
    async def refresh(self):
        data = await self.payload()
        week = week_key(data.get("week"))
        plan = validate(data["plan"]) if "plan" in data else None
        if plan and plan["week"] != week:
            raise ValueError("草稿周次不匹配")
        events = await self.plugin._fetch_and_cache()
        if events is None:
            raise ValueError("自动日历获取失败，当前编辑内容已保留")
        if plan:
            return dict(plan=merge_plan(plan, events, keep_missing=week < monday(self.plugin._now_bj())))
        return dict(plan=from_events(week, events))

    @endpoint
    async def update(self):
        data = await self.payload()
        state = save_state(self.plugin.data_dir, week_key(data.get("week")),
                           data.get("action"), data.get("revision"), data.get("plan"))
        return dict(revision=state["revision"], active=state["active"] is not None,
                    applied=state["active"] is not None and state["draft"] == state["active"])

    @endpoint
    async def preview(self):
        plan = validate((await self.payload()).get("plan"))
        async with self.plugin._render_lock:
            png, result = await asyncio.to_thread(
                preview_data, plan, self.plugin._now_bj(), self.plugin.font_path,
            )
        # 保留少量原图，下载时取预览对应的同一版，不写入机器人的出图目录。
        token = secrets.token_hex(16)
        self.exports[token] = (monotonic(), png)
        while len(self.exports) > 4:
            self.exports.popitem(last=False)
        return dict(result, token=token)

    @endpoint
    async def download(self):
        token = self.web.request.query.get("token")
        item = self.exports.get(token)
        if not item or monotonic() - item[0] > 600:
            raise ValueError("预览已过期，请刷新预览后重试")

        async def content():
            yield item[1]

        return self.web.stream_response(content(), content_type="image/png", headers={
            "Content-Disposition": 'attachment; filename="jiaran.png"',
            "Cache-Control": "no-store",
        })


def register_editor(plugin):
    if not callable(getattr(plugin.context, "register_web_api", None)):
        return None
    try:
        from astrbot.api import web
    except ImportError:
        log.warning("当前 AstrBot 缺少插件页面 API，已保留日程表指令")
        return None
    editor = Editor(plugin, web)
    try:
        editor.register()
    except Exception:
        editor.close()
        log.exception("日程编辑器注册失败，已保留日程表指令")
        return None
    return editor
