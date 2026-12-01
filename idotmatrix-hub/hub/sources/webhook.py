"""A small HTTP endpoint on your local network that anything can push to.

Use it for phone app notifications (WhatsApp, Instagram, ...) via MacroDroid /
Tasker / iOS Shortcuts, or for any live status (CPU, build status, stock
price, ...) from scripts.

Every request needs the shared key: header `X-Hub-Key: <key>` or `?key=<key>`.
Parameters can be sent as JSON body, form body or query string.

  POST /notify  app=WhatsApp title="Mom" text="Call me"   -> alert + unread +1
  POST /count   app=WhatsApp count=5                       -> set unread count (0 clears)
  POST /status  id=cpu label=CPU value=42%                 -> show a status row (empty value removes it)
  POST /clear   [app=WhatsApp]                             -> clear one or all counters
  GET  /        -> health check + current counters
"""

from __future__ import annotations

import asyncio
import hmac
import logging

from aiohttp import web

from ..state import Alert, HubState

log = logging.getLogger("hub.webhook")

# Known apps -> (short label, color, icon)
APPS = {
    "whatsapp": ("WHATS", (37, 211, 102), "chat"),
    "whatsapp business": ("WABIZ", (37, 211, 102), "chat"),
    "telegram": ("TGRAM", (40, 160, 230), "chat"),
    "instagram": ("INSTA", (225, 48, 108), "chat"),
    "messenger": ("MSNGR", (0, 132, 255), "chat"),
    "signal": ("SGNL", (58, 118, 240), "chat"),
    "messages": ("SMS", (60, 200, 90), "chat"),
    "discord": ("DSCRD", (88, 101, 242), "chat"),
    "teams": ("TEAMS", (98, 100, 167), "chat"),
    "microsoft teams": ("TEAMS", (98, 100, 167), "chat"),
    "linkedin": ("LNKDN", (10, 102, 194), "chat"),
    "gmail": ("GMAIL", (234, 67, 53), "mail"),
    "outlook": ("OUTLK", (0, 120, 212), "mail"),
    "slack": ("SLACK", (224, 30, 90), "slack"),
    "phone": ("CALL", (60, 200, 90), "bell"),
    "youtube": ("YT", (255, 0, 0), "bell"),
    "x": ("X", (200, 200, 200), "chat"),
    "twitter": ("X", (200, 200, 200), "chat"),
}


def _hex(color: str | None, default):
    if not color:
        return default
    color = color.strip().lstrip("#")
    try:
        return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return default


def _app_meta(app: str, color: str | None = None, label: str | None = None):
    short, col, icon = APPS.get(app.lower().strip(), (app[:5].upper(), (255, 200, 0), "bell"))
    return (label or short)[:5].upper(), _hex(color, col), icon


async def run(state: HubState, cfg: dict) -> None:
    secret = str(cfg.get("key", ""))
    if len(secret) < 12 or secret.startswith("change-me"):
        log.error("webhook: set a long random `key` in [webhook] (at least 12 characters)")
        return
    notify_ttl = float(cfg.get("clear_after_minutes", 30)) * 60

    async def params(request: web.Request) -> dict:
        p = dict(request.query)
        if request.can_read_body:
            if request.content_type == "application/json":
                try:
                    body = await request.json()
                    if isinstance(body, dict):
                        p.update({k: v for k, v in body.items() if v is not None})
                except Exception:  # noqa: BLE001
                    raise web.HTTPBadRequest(text="invalid JSON")
            else:
                p.update(dict(await request.post()))
        return p

    @web.middleware
    async def auth(request: web.Request, handler):
        given = request.headers.get("X-Hub-Key") or request.query.get("key", "")
        if not hmac.compare_digest(str(given), secret):
            raise web.HTTPUnauthorized(text="bad or missing key")
        return await handler(request)

    async def notify(request: web.Request) -> web.Response:
        p = await params(request)
        app = str(p.get("app") or "Phone")
        title = str(p.get("title") or app)
        text = str(p.get("text") or p.get("message") or "")
        label, color, icon = _app_meta(app, p.get("color"), p.get("label"))
        state.bump(f"app:{app.lower()}", label, color, icon, ttl=notify_ttl)
        if str(p.get("silent", "")).lower() not in ("1", "true", "yes"):
            state.push_alert(Alert(label, icon, color, title, text))
        log.info("notify: %s | %s | %s", app, title, text[:60])
        return web.json_response({"ok": True})

    async def count(request: web.Request) -> web.Response:
        p = await params(request)
        app = str(p.get("app") or "")
        if not app:
            raise web.HTTPBadRequest(text="app is required")
        try:
            n = int(p.get("count", 0))
        except ValueError:
            raise web.HTTPBadRequest(text="count must be a number")
        label, color, icon = _app_meta(app, p.get("color"), p.get("label"))
        ttl = float(p["ttl"]) if p.get("ttl") else None
        state.set_count(f"app:{app.lower()}", label, n, color, icon, ttl=ttl)
        return web.json_response({"ok": True})

    async def status(request: web.Request) -> web.Response:
        p = await params(request)
        key = str(p.get("key_name") or p.get("id") or p.get("label") or "")
        if not key:
            raise web.HTTPBadRequest(text="label is required")
        if str(p.get("value", "")) == "":
            state.remove_status(key)
        else:
            ttl = float(p["ttl"]) if p.get("ttl") else None
            state.set_status(key, str(p.get("label", key))[:6], str(p["value"]),
                             _hex(p.get("color"), (255, 200, 0)), ttl)
        return web.json_response({"ok": True})

    async def clear(request: web.Request) -> web.Response:
        p = await params(request)
        app = p.get("app")
        state.clear(f"app:{str(app).lower()}" if app else None)
        return web.json_response({"ok": True})

    async def health(request: web.Request) -> web.Response:
        return web.json_response({
            "ok": True,
            "counters": {k: {"label": c.label, "count": c.count} for k, c in state.counters.items()},
            "statuses": {k: {"label": s.label, "value": s.value} for k, s in state.statuses.items()},
            "weather": state.weather,
        })

    app = web.Application(middlewares=[auth])
    app.add_routes([
        web.post("/notify", notify), web.get("/notify", notify),
        web.post("/count", count), web.get("/count", count),
        web.post("/status", status), web.get("/status", status),
        web.post("/clear", clear),
        web.get("/", health),
    ])
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    host = cfg.get("host", "0.0.0.0")
    port = int(cfg.get("port", 8765))
    await web.TCPSite(runner, host, port).start()
    log.info("webhook: listening on http://%s:%d", host, port)
    try:
        await asyncio.Event().wait()  # keep the server alive
    finally:
        await runner.cleanup()
