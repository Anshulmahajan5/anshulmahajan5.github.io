"""Decides what the frame shows, in the priority order chosen in the control panel."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta

from . import render as R
from .config import hex_to_rgb
from .demo import render_demo
from .display import Display
from .state import Alert, HubState

log = logging.getLogger("hub.screens")

IDLE_ORDER = ["clock", "weather_pc", "pc", "apps", "notifications", "unread"]


def in_quiet(q: dict, now: datetime) -> bool:
    if not q.get("enabled"):
        return False
    try:
        s = datetime.strptime(q["start"], "%H:%M").time()
        e = datetime.strptime(q["end"], "%H:%M").time()
    except (KeyError, ValueError):
        return False
    t = now.time()
    return (s <= t < e) if s < e else (t >= s or t < e)


class Director:
    def __init__(self, state: HubState, display: Display, get_cfg) -> None:
        self.state = state
        self.display = display
        self.get_cfg = get_cfg
        self.alert: Alert | None = None
        self.alert_until = 0.0
        self.idle_idx = 0
        self.idle_switch = 0.0
        self.brightness: int | None = None

    def colors(self, cfg: dict) -> dict:
        c = dict(R.DEFAULT_COLORS)
        for k, v in (cfg["display"].get("colors") or {}).items():
            c[k] = hex_to_rgb(v, c.get(k, (200, 200, 200)))
        return c

    async def run(self) -> None:
        while True:
            cfg = self.get_cfg()
            now = datetime.now().astimezone()
            quiet = in_quiet(cfg["display"]["quiet"], now)
            want = int(cfg["display"]["quiet"]["brightness"] if quiet else cfg["device"]["brightness"])
            if want != self.brightness:
                await self.display.set_brightness(want)
                self.brightness = want
            try:
                name, img = self.pick(cfg, now, quiet)
            except Exception:  # noqa: BLE001
                log.exception("could not draw screen")
                name, img = "error", R.card_text([("OOPS", R.RED)], R.RED)
            self.state.screen = name
            await self.display.show(img)
            self.state.changed.clear()
            try:
                await asyncio.wait_for(self.state.changed.wait(),
                                       timeout=max(0.5, float(cfg["display"]["refresh_seconds"])))
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(0.3)  # don't flood Bluetooth when many things change at once

    # ------------------------------------------------------------------
    def pick(self, cfg: dict, now: datetime, quiet: bool):
        d = cfg["display"]
        h24 = cfg["device"].get("hour24", False)
        colors = self.colors(cfg)
        t = time.time()

        if self.state.forced and t < self.state.forced[1]:
            name = self.state.forced[0]
            return f"{name} (preview)", render_demo(name, colors, h24, now)

        for item in d["priority"]:
            if not item.get("on", True):
                continue
            p = item["id"]
            if p == "alarm" and self.state.alarm.get("ringing"):
                return "alarm", R.card_alarm(self.state.alarm, now, colors["alarm"], h24)

            if p == "alert":
                a = self._current_alert(d, quiet, t)
                if a:
                    remaining = (self.alert_until - t) / max(1, d["alert_seconds"])
                    age = R.age_text(t - a.created) if a.kind == "slack" else None
                    return a.kind, R.card_message(a.icon, a.color or colors[a.kind], a.sender, a.text,
                                                  now, remaining, h24, badge=a.badge, age=age)

            if p == "meeting" and cfg["calendar"].get("enabled"):
                window = timedelta(minutes=int(d.get("meeting_window_minutes", 15)))
                for m in self.state.meetings:
                    until = m["start"] - now
                    if timedelta(seconds=-60) < until <= window:
                        return "meeting", R.card_meeting(m, now, colors["meeting"], h24,
                                                         int(d.get("meeting_window_minutes", 15)))

            if p == "music" and cfg["music"].get("enabled") and self.state.music:
                m = dict(self.state.music)
                if t - m.get("updated", 0) < 15:
                    if m.get("playing"):
                        m["position"] = (m.get("position") or 0) + (t - m["updated"])
                        if m.get("duration"):
                            m["position"] = min(m["position"], m["duration"])
                    return "music", R.card_music(m, now, colors["music"], h24)

            if p == "render" and cfg["render"].get("enabled") and self.state.render:
                return "render", R.card_render(self.state.render, now, colors["render"])

            if p == "idle":
                return self._idle(cfg, now, colors, h24, t)
        return self._idle(cfg, now, colors, h24, t)

    def _current_alert(self, d: dict, quiet: bool, t: float) -> Alert | None:
        if self.alert and t < self.alert_until:
            return self.alert
        self.alert = None
        q = self.state.alerts
        if not q:
            return None
        if quiet and not d["quiet"].get("alerts"):
            q.clear()  # counters still update; just no pop-ups at night
            return None
        if len(q) > 3:  # burst: one summary instead of a long queue
            kinds = sorted({a.kind.upper() for a in q})
            n = len(q)
            q.clear()
            self.alert = Alert("phone", "bell", None, f"{n} NEW", " ".join(kinds))
        else:
            self.alert = q.popleft()
        self.alert_until = t + max(3, int(d["alert_seconds"]))
        return self.alert

    def _idle(self, cfg, now, colors, h24, t):
        d = cfg["display"]
        enabled = d.get("idle_screens", {})
        recent = [n for n in self.state.notifications if t - n["time"] < 2 * 3600]
        avail = []
        for name in IDLE_ORDER:
            if not enabled.get(name, False):
                continue
            if name in ("pc", "apps") and not cfg["pc"].get("enabled"):
                continue
            if name == "weather_pc" and not (cfg["weather"].get("enabled") or cfg["pc"].get("enabled")):
                continue
            if name == "apps" and not self.state.apps:
                continue
            if name == "notifications" and not recent:
                continue
            if name == "unread" and not self.state.unread_rows():
                continue
            avail.append(name)
        if not avail:
            avail = ["clock"]
        if t >= self.idle_switch:
            self.idle_idx += 1
            self.idle_switch = t + max(3, int(d.get("idle_seconds", 10)))
        name = avail[self.idle_idx % len(avail)]
        weather = self.state.weather if cfg["weather"].get("enabled") else None
        pc = self.state.pc if cfg["pc"].get("enabled") else None
        c = colors[name]
        online = self.state.device.get("status") in ("connected", "preview")
        if name == "clock":
            return name, R.card_clock(now, weather, pc, c, h24, online)
        if name == "weather_pc":
            return name, R.card_weather_pc(weather, pc, c)
        if name == "pc":
            return name, R.card_pc(pc, c)
        if name == "apps":
            return name, R.card_apps(self.state.apps, c)
        if name == "notifications":
            return name, R.card_notifications(recent, now, c, h24)
        return name, R.card_unread(self.state.unread_rows(), c)
