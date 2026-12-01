"""Sample data so every screen (and every option) can be previewed without real sources."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from . import render as R


def render_demo(screen: str, colors: dict, hour24: bool = True, now: datetime | None = None,
                opts: dict | None = None, variant: str = ""):
    now = now or datetime.now()
    t = now.timestamp()
    o = (opts or {}).get(screen, {})
    weather = {"temp": 24, "code": 2, "is_day": True}
    pc = {"cpu": 42, "ram": 68, "gpu": 37, "gpu_temp": 61, "net_down": 1.2e6, "net_up": 2.0e6}
    c = colors.get(screen, R.DEFAULT_COLORS.get(screen, (200, 200, 200)))
    if screen == "clock":
        return R.card_clock(now, weather, pc, c, hour24, True, o)
    if screen == "weather_pc":
        return R.card_weather_pc(weather, pc, c, o)
    if screen == "pc":
        return R.card_pc(pc, c, o)
    if screen == "apps":
        return R.card_apps([{"label": "Teams", "running": True, "color": (98, 100, 230)},
                            {"label": "Chrome", "running": True, "color": (250, 190, 30)},
                            {"label": "Spotify", "running": False, "color": (30, 215, 96)},
                            {"label": "Blender", "running": True, "color": (245, 120, 20)}], c)
    if screen == "unread":
        return R.card_unread([{"label": "MAIL", "value": "3", "color": (30, 150, 245)},
                              {"label": "SLACK", "value": "2", "color": (170, 70, 235)},
                              {"label": "WAPP", "value": "14", "color": (37, 211, 102)}], c)
    if screen == "notifications":
        return R.card_notifications([{"label": "TEAMS", "color": (98, 100, 230), "time": t - 60},
                                     {"label": "DISCORD", "color": (88, 101, 242), "time": t - 120},
                                     {"label": "WAPP", "color": (37, 211, 102), "time": t - 300},
                                     {"label": "INSTA", "color": (225, 48, 108), "time": t - 900}], now, c, hour24)
    if screen == "music":
        return R.card_music({"title": "Chill Vibes", "artist": "Lofi Girl", "position": 134,
                             "duration": 225, "playing": True}, now, c, hour24, o)
    if screen == "mail":
        return R.card_message("mail", c, "Alex Chen", "Project update for Q3 launch", now, 0.6, hour24,
                              badge=3, layout=o.get("layout", "detail"))
    if screen == "slack":
        return R.card_message("slack", c, "Sam", "Great! Let's ship it today", now, 0.6, hour24, age="1M",
                              show_text=o.get("show_text", True))
    if screen == "phone":
        return R.card_message("chat", (37, 211, 102), "Mom", "Call me when you are free", now, 0.6, hour24,
                              show_text=o.get("show_text", True))
    if screen == "meeting":
        return R.card_meeting({"title": "Design Sync", "start": now + timedelta(minutes=8, seconds=35)},
                              now, c, hour24, 15, o)
    if screen == "render":
        return R.card_render({"name": "Product_Hero", "progress": 0.68, "eta": 765, "frame": 170, "frames": 250,
                              "jobs": 1, "started": time.time() - 600}, now, c, o)
    if screen == "alarm":
        return R.card_alarm({"meeting": {"title": "Design Sync", "start": now + timedelta(minutes=30)}},
                            now, c, hour24, o)
    return R.card_text([("?", (200, 200, 200))])
