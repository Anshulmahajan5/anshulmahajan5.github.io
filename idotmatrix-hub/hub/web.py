"""Control panel: a local web app on http://127.0.0.1:8766 (this computer only)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sys
import time
from datetime import date, datetime
from pathlib import Path

from aiohttp import web

from . import config as C
from .demo import render_demo
from .display import png_bytes, scan
from .render import DEFAULT_COLORS
from .version import BUILD
from .sources.gcal import CalendarService
from .sources.render_watch import update_render
from .system import lan_ip

log = logging.getLogger("hub.web")
STATIC = Path(__file__).parent / "static"
EXTRAS = Path(__file__).parent.parent / "extras"


def _json_default(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, bytes):
        return None
    if isinstance(o, tuple):
        return list(o)
    if hasattr(o, "__dict__"):
        return o.__dict__
    return str(o)


def jresp(data, status=200):
    return web.Response(text=json.dumps(data, default=_json_default), status=status,
                        content_type="application/json")


def rgb_hex(c) -> str:
    try:
        return "#%02x%02x%02x" % tuple(c)
    except Exception:  # noqa: BLE001
        return "#cccccc"


async def start_web(hub, port: int) -> None:
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}

    @web.middleware
    async def no_stale(request: web.Request, handler):
        resp = await handler(request)
        if request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"  # always check for a newer file
        return resp

    @web.middleware
    async def guard(request: web.Request, handler):
        # Block DNS-rebinding and cross-site requests from other web pages.
        if request.host not in allowed_hosts:
            raise web.HTTPForbidden(text="forbidden host")
        origin = request.headers.get("Origin")
        if request.method != "GET" and origin and origin not in allowed_origins:
            raise web.HTTPForbidden(text="forbidden origin")
        return await handler(request)

    # ---- pages -----------------------------------------------------------
    def _asset_tag(name: str) -> str:
        """Fingerprint of a static file, so an updated app never shows an old cached page."""
        import hashlib

        return hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]

    async def index(request):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for name in ("app.js", "style.css"):
            html = html.replace(f"/static/{name}", f"/static/{name}?v={_asset_tag(name)}")
        return web.Response(text=html, content_type="text/html",
                            headers={"Cache-Control": "no-store, max-age=0"})

    async def blender_addon(request):
        return web.FileResponse(EXTRAS / "blender_pixelhub.py", headers={
            "Content-Disposition": "attachment; filename=blender_pixelhub.py"})

    # ---- data ------------------------------------------------------------
    async def meta(request):
        return jresp({
            "screens": [{"id": k, "label": v[0], "desc": v[1]} for k, v in C.SCREENS.items()],
            "priority_labels": C.PRIORITY_ITEMS,
            "lead_options": C.LEAD_OPTIONS,
            "screen_options": {k: [{"key": o[0], "label": o[1], "type": o[2], "default": o[3],
                                    "choices": o[4], "help": o[5] if len(o) > 5 else ""} for o in v]
                               for k, v in C.SCREEN_OPTIONS.items()},
            "update_modes": C.UPDATE_MODES,
            "effects": C.EFFECTS,
            "default_colors": {k: rgb_hex(v) for k, v in DEFAULT_COLORS.items()},
            "lan_ip": lan_ip(),
            "build": BUILD,
            "platform": sys.platform,
            "preview": hub.preview,
        })

    async def get_config(request):
        return jresp(C.masked(hub.cfg))

    async def post_config(request):
        new = await request.json()
        if not isinstance(new, dict):
            raise web.HTTPBadRequest(text="expected an object")
        hub.update_config(new)
        return jresp({"ok": True, "config": C.masked(hub.cfg)})

    async def get_state(request):
        s = hub.state
        t = time.time()
        music = dict(s.music) if s.music else None
        if music and music.get("playing"):
            music["position"] = min(music.get("duration") or 1e9, music["position"] + t - music["updated"])
        since = float(request.query.get("log_since", 0))
        return jresp({
            "now": datetime.now().astimezone().isoformat(),
            "screen": s.screen,
            "device": s.device,
            "weather": s.weather,
            "pc": s.pc,
            "apps": [dict(a, color=rgb_hex(a["color"])) for a in s.apps],
            "music": music,
            "render": s.render,
            "unread": [dict(r, color=rgb_hex(r["color"])) for r in s.unread_rows()],
            "notifications": [dict(n, color=rgb_hex(n["color"])) for n in list(s.notifications)[:10]],
            "recent_alerts": list(s.recent_alerts)[:10],
            "calendar": s.calendar,
            "meetings": [{"title": m["title"], "start": m["start"], "end": m["end"]} for m in s.meetings[:10]],
            "alarm": {k: v for k, v in s.alarm.items() if k != "meeting"},
            "keep_awake": hub.awake,
            "manual_off": s.manual_off,
            "paused_until": (None if not hub.display.paused() else
                             ("forever" if hub.display.paused_until == float("inf") else hub.display.paused_until)),
            "desktop": hub.on_show_window is not None,
            "logs": [line for line in hub.logs.lines if line["t"] > since][-150:],
            "sources": {k: not v[0].done() for k, v in hub.tasks.items()},
            "self_usage": s.self_usage,
            "source_status": s.source_status,
            "pcn_log": [dict(x) for x in list(s.pcn_log)[:12]],
            "has_idle_gif": (C.DATA_DIR / "idle.gif").exists(),
            "priority": hub.priority,
            "frame_mode": s.frame_mode,
            "writes": {"hour": sum(1 for w in s.writes if w > t - 3600),
                       "day": len(s.writes)},
        })

    async def frame_png(request):
        return web.Response(body=hub.state.frame_png or b"", content_type="image/png",
                            headers={"Cache-Control": "no-store"})

    async def screen_png(request):
        name = request.match_info["name"]
        if name not in C.SCREENS:
            raise web.HTTPNotFound()
        from . import render as R

        colors = hub.director.colors(hub.cfg)
        R.STYLE["border"] = max(0.2, min(1.0, float(hub.cfg["care"].get("border_brightness", 60)) / 100))
        img = render_demo(name, colors, hub.cfg["device"].get("hour24", False),
                          opts=hub.cfg["display"].get("screen_opts", {}))
        return web.Response(body=png_bytes(img), content_type="image/png",
                            headers={"Cache-Control": "no-store"})

    async def icon_png(request):
        from PIL import Image, ImageDraw

        from .render import ICONS, draw_icon, icon_size

        name = request.match_info["name"]
        if name not in ICONS:
            raise web.HTTPNotFound()
        w, h = icon_size(name)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw_icon(ImageDraw.Draw(img), (0, 0), name, C.hex_to_rgb(request.query.get("c", "#ffffff")))
        return web.Response(body=png_bytes(img), content_type="image/png",
                            headers={"Cache-Control": "max-age=3600"})

    # ---- actions -----------------------------------------------------------
    async def action(request):
        p = await request.json()
        a = p.get("action")
        if a == "show":
            hub.state.forced = (p["screen"], time.time() + 15)
        elif a == "stop_preview":
            hub.state.forced = None
        elif a == "test_alert":
            from .state import Alert

            hub.state.push_alert(Alert("phone", "bell", None, "Pixel Hub", "This is a test alert"))
        elif a == "scan":
            try:
                return jresp({"ok": True, "devices": await scan()})
            except Exception as exc:  # noqa: BLE001
                return jresp({"ok": False, "error": f"Bluetooth scan failed: {exc}"})
        elif a == "screen_on":
            await hub.display.power(True)
        elif a == "screen_off":
            await hub.display.power(False)
        elif a == "check_calendar":
            hub.calendar.check_now()
        elif a == "test_alarm":
            hub.calendar.test_alarm()
        elif a == "dismiss_alarm":
            hub.calendar.dismiss()
        elif a == "snooze_alarm":
            hub.calendar.snooze()
        elif a == "new_phone_key":
            cfg = json.loads(json.dumps(hub.cfg))
            cfg["phone"]["key"] = secrets.token_urlsafe(12)
            hub.update_config(C.masked(cfg))
        elif a == "pause":
            await hub.pause_for_phone(p.get("minutes"))
        elif a == "resume":
            hub.display.resume()
        elif a == "handback_test":
            await hub.display.pause(20, **hub.handback_args())  # 20 s, then Pixel Hub takes over again
        elif a == "install_blender_addon":
            from .blender_addon import install

            return jresp(await asyncio.to_thread(install))
        elif a == "save_blender_addon":
            from .blender_addon import save_copy

            return jresp(await asyncio.to_thread(save_copy))
        elif a == "frame_off":
            hub.state.manual_off = True
        elif a == "frame_on":
            hub.state.manual_off = False
        elif a == "clear_unread":
            hub.state.clear()
        else:
            raise web.HTTPBadRequest(text=f"unknown action {a!r}")
        hub.state.poke()
        return jresp({"ok": True})

    async def idle_gif_upload(request):
        """Any GIF/PNG -> 32x32 animated GIF the frame can loop by itself."""
        import io

        from PIL import Image, ImageSequence

        raw = await request.read()
        if len(raw) > 8 * 1024 * 1024:
            return jresp({"ok": False, "error": "File is too big (max 8 MB)."}, 400)
        try:
            src = Image.open(io.BytesIO(raw))
            frames, durations = [], []
            for i, fr in enumerate(ImageSequence.Iterator(src)):
                if i >= 64:
                    break
                fr = fr.convert("RGBA")
                bg = Image.new("RGBA", fr.size, (0, 0, 0, 255))
                fr = Image.alpha_composite(bg, fr).convert("RGB")
                # pixel art stays crisp; bigger pictures are scaled smoothly
                method = Image.NEAREST if max(fr.size) <= 128 else Image.LANCZOS
                frames.append(fr.resize((32, 32), method))
                durations.append(max(40, int(fr.info.get("duration") or src.info.get("duration") or 100)))
        except Exception as exc:  # noqa: BLE001
            return jresp({"ok": False, "error": f"Not a picture Pixel Hub can read ({exc})."}, 400)
        out = io.BytesIO()
        frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=durations,
                       loop=0, optimize=True, disposal=2)
        data = out.getvalue()
        if len(data) > 120_000:
            return jresp({"ok": False, "error": "That animation is too big for the frame. Try a shorter one (fewer frames)."}, 400)
        C.DATA_DIR.mkdir(exist_ok=True)
        (C.DATA_DIR / "idle.gif").write_bytes(data)
        hub.state.poke()
        return jresp({"ok": True, "frames": len(frames), "bytes": len(data)})

    async def idle_gif_get(request):
        p = C.DATA_DIR / "idle.gif"
        if not p.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Cache-Control": "no-store"})

    async def idle_gif_clear(request):
        (C.DATA_DIR / "idle.gif").unlink(missing_ok=True)
        return jresp({"ok": True})

    async def own_png(request):
        from . import render as R

        img = R.card_text([("FRAME'S", (200, 200, 210)), ("OWN GIF", (40, 215, 90)), ("IDOT APP", (120, 120, 140))],
                          (40, 215, 90))
        return web.Response(body=png_bytes(img), content_type="image/png")

    async def effect_png(request):
        from . import render as R

        anim = hub.cfg["display"].get("idle_animation", {})
        style = int(request.match_info["style"])
        cols = [C.hex_to_rgb(c) for c in anim.get("colors") or ["#ff2d75", "#00c8ff"]]
        return web.Response(body=png_bytes(R.effect_preview(style, cols, time.time())),
                            content_type="image/png", headers={"Cache-Control": "no-store"})

    async def window_show(request):
        """A second launch of the app asks this one to show its window instead."""
        if hub.on_show_window:
            hub.on_show_window()
            return jresp({"ok": True, "window": True})
        import webbrowser

        webbrowser.open(f"http://127.0.0.1:{hub.port}")
        return jresp({"ok": True, "window": False})

    async def shutdown(request):
        """A newer Pixel Hub asks this one to quit so it can take over."""
        log.info("another Pixel Hub is starting - closing this one")

        async def bye():
            await asyncio.sleep(0.3)
            try:
                await asyncio.wait_for(hub.shutdown(), timeout=8)
            finally:
                os._exit(0)

        asyncio.create_task(bye())
        return jresp({"ok": True})

    async def render_update(request):
        p = await request.json() if request.content_type == "application/json" else dict(await request.post())
        update_render(hub.state, p, source="api")
        return jresp({"ok": True})

    async def cal_client(request):
        text = await request.text()
        try:
            CalendarService.save_client_file(text)
        except (ValueError, json.JSONDecodeError) as exc:
            return jresp({"ok": False, "error": str(exc)}, 400)
        hub.calendar._status()
        return jresp({"ok": True})

    async def cal_connect(request):
        async def go():
            try:
                await hub.calendar.connect()
            except Exception as exc:  # noqa: BLE001
                log.warning("Google sign-in failed: %s", exc)
                hub.calendar._status(message=f"Sign-in failed: {exc}", connecting=False)

        asyncio.create_task(go())
        return jresp({"ok": True})

    async def cal_disconnect(request):
        hub.calendar.disconnect()
        return jresp({"ok": True})

    app = web.Application(middlewares=[guard, no_stale], client_max_size=1024 ** 2)
    app.router.add_get("/", index)
    app.router.add_static("/static/", STATIC)
    app.router.add_get("/extras/blender_pixelhub.py", blender_addon)
    app.router.add_get("/api/meta", meta)
    app.router.add_get("/api/config", get_config)
    app.router.add_post("/api/config", post_config)
    app.router.add_get("/api/state", get_state)
    app.router.add_get("/api/frame.png", frame_png)
    app.router.add_get("/api/screen/{name}.png", screen_png)
    app.router.add_get("/api/icon/{name}.png", icon_png)
    app.router.add_post("/api/action", action)
    app.router.add_post("/api/render", render_update)
    app.router.add_post("/api/shutdown", shutdown)
    app.router.add_post("/api/window/show", window_show)
    app.router.add_post("/api/idle_gif", idle_gif_upload)
    app.router.add_get("/api/idle_gif.gif", idle_gif_get)
    app.router.add_post("/api/idle_gif/clear", idle_gif_clear)
    app.router.add_get("/api/effect/{style}.png", effect_png)
    app.router.add_get("/api/own.png", own_png)
    app.router.add_post("/api/calendar/client", cal_client)
    app.router.add_post("/api/calendar/connect", cal_connect)
    app.router.add_post("/api/calendar/disconnect", cal_disconnect)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
