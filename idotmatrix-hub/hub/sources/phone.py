"""Wi-Fi endpoint that your phone (or any script) pushes notifications to.

Listens on your local network (default port 8765). Every request needs the
key shown in the control panel: header `X-Hub-Key: <key>` or `?key=<key>`.
Parameters may be JSON body, form body or query string.

  POST /notify  app=WhatsApp title=Mom text="Call me"   alert + unread +1
  POST /count   app=WhatsApp count=5                    set an unread count (0 clears)
  POST /status  id=build label=BUILD value=OK           custom status row (empty value removes)
  POST /render  name=KeyShot progress=0.42 eta=600      render progress from another PC
  POST /clear   [app=WhatsApp]                          clear one or all counters
  GET  /        health check
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time

from aiohttp import web

from ..config import hex_to_rgb
from ..state import Alert, HubState

log = logging.getLogger("hub.phone")

# app name -> (short label, color, icon)
APPS = {
    "whatsapp": ("WAPP", (37, 211, 102), "chat"),
    "whatsapp business": ("WBIZ", (37, 211, 102), "chat"),
    "telegram": ("TGRM", (40, 160, 230), "chat"),
    "instagram": ("INSTA", (225, 48, 108), "chat"),
    "messenger": ("MSGR", (0, 132, 255), "chat"),
    "signal": ("SGNL", (58, 118, 240), "chat"),
    "messages": ("SMS", (60, 200, 90), "chat"),
    "discord": ("DISC", (88, 101, 242), "chat"),
    "teams": ("TEAMS", (98, 100, 230), "chat"),
    "microsoft teams": ("TEAMS", (98, 100, 230), "chat"),
    "linkedin": ("LNKD", (10, 102, 194), "chat"),
    "gmail": ("GMAIL", (234, 67, 53), "mail"),
    "outlook": ("OUTLK", (0, 120, 212), "mail"),
    "slack": ("SLACK", (170, 70, 235), "slack"),
    "phone": ("CALL", (60, 200, 90), "bell"),
    "youtube": ("YT", (255, 0, 0), "bell"),
    "x": ("X", (200, 200, 200), "chat"),
    "twitter": ("X", (200, 200, 200), "chat"),
}


def app_meta(app: str, color=None, label=None):
    short, col, icon = APPS.get(app.lower().strip(), (app[:5].upper(), (245, 200, 30), "bell"))
    return (label or short)[:5].upper(), hex_to_rgb(color, col) if color else col, icon


async def run(state: HubState, cfg: dict) -> None:
    secret = str(cfg.get("key", ""))
    ttl = float(cfg.get("clear_after_minutes", 30)) * 60

    async def params(request: web.Request) -> dict:
        p = dict(request.query)
        if request.can_read_body:
            if request.content_type == "application/json":
                try:
                    body = await request.json()
                except Exception:  # noqa: BLE001
                    raise web.HTTPBadRequest(text="invalid JSON")
                if isinstance(body, dict):
                    p.update({k: v for k, v in body.items() if v is not None})
            else:
                p.update(dict(await request.post()))
        return p

    @web.middleware
    async def auth(request: web.Request, handler):
        given = request.headers.get("X-Hub-Key") or request.query.get("key", "")
        if not secret or not hmac.compare_digest(str(given), secret):
            raise web.HTTPUnauthorized(text="bad or missing key")
        return await handler(request)

    async def notify(request):
        p = await params(request)
        app = str(p.get("app") or "Phone")
        title = str(p.get("title") or app)
        text = str(p.get("text") or p.get("message") or "")
        label, color, icon = app_meta(app, p.get("color"), p.get("label"))
        state.bump(f"app:{app.lower()}", label, color, icon, ttl=ttl)
        state.notifications.appendleft({"app": app, "label": label, "color": color,
                                        "title": title, "text": text, "time": time.time()})
        if str(p.get("silent", "")).lower() not in ("1", "true", "yes"):
            state.push_alert(Alert("phone", icon, color, title, text))
        log.info("phone: %s | %s | %s", app, title, text[:60])
        return web.json_response({"ok": True})

    async def count(request):
        p = await params(request)
        app = str(p.get("app") or "")
        if not app:
            raise web.HTTPBadRequest(text="app is required")
        try:
            n = int(p.get("count", 0))
        except ValueError:
            raise web.HTTPBadRequest(text="count must be a number")
        label, color, icon = app_meta(app, p.get("color"), p.get("label"))
        state.set_count(f"app:{app.lower()}", label, n, color, icon,
                        ttl=float(p["ttl"]) if p.get("ttl") else None)
        return web.json_response({"ok": True})

    async def status(request):
        p = await params(request)
        key = str(p.get("id") or p.get("label") or "")
        if not key:
            raise web.HTTPBadRequest(text="id or label is required")
        if str(p.get("value", "")) == "":
            state.remove_status(key)
        else:
            state.set_status(key, str(p.get("label", key))[:5], str(p["value"]),
                             hex_to_rgb(p.get("color"), (245, 200, 30)),
                             float(p["ttl"]) if p.get("ttl") else None)
        return web.json_response({"ok": True})

    async def render(request):
        from .render_watch import update_render

        update_render(state, await params(request), source="network")  # e.g. a render PC on your network
        return web.json_response({"ok": True})

    async def clear(request):
        p = await params(request)
        app = p.get("app")
        state.clear(f"app:{str(app).lower()}" if app else None)
        return web.json_response({"ok": True})

    async def health(request):
        return web.json_response({"ok": True, "unread": state.unread_rows() and len(state.counters)})

    app = web.Application(middlewares=[auth])
    for path, handler in (("/notify", notify), ("/count", count), ("/status", status),
                          ("/render", render), ("/clear", clear)):
        app.router.add_post(path, handler)
        app.router.add_get(path, handler)
    app.router.add_get("/", health)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    port = int(cfg.get("port", 8765))
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError as exc:
        log.error("phone: port %d is busy (%s)", port, exc)
        state.status("phone", False, f"Port {port} is used by another program. Pick another port below "
                                     "(and update it in your phone's automation).")
        await runner.cleanup()
        return
    state.status("phone", True, f"Listening on port {port}.")
    log.info("phone: listening on port %d", port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
