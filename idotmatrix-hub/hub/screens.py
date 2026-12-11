"""Decides what the frame shows, and protects the frame while doing it.

Priority order and per-screen options come from the control panel.

Frame care:
* Routine updates are rate-limited (gentle 15 s / balanced 6 s / live 2 s).
  Only alarms, new alerts and screen switches go out immediately.
* Unchanged images are never re-sent.
* Away from the PC (no mouse/keyboard) or quiet hours -> dim or screen off.
* Brightness is capped; borders are dimmed; backgrounds are always black.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta

from . import render as R
from .config import DATA_DIR, UPDATE_MODES, hex_to_rgb
from .demo import render_demo
from .display import Display
from .state import Alert, HubState
from .system import user_idle_seconds

log = logging.getLogger("hub.screens")

IDLE_ORDER = ["clock", "weather_pc", "pc", "apps", "notifications", "unread"]
GIF_PATH = DATA_DIR / "idle.gif"
URGENT = {"alarm", "mail", "slack", "phone"}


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
        self.alert_len = 20
        self.idle_idx = 0
        self.idle_switch = 0.0
        self.brightness: int | None = None
        self.last_upload = 0.0
        self.last_screen = ""
        self.idle_secs: float | None = None
        self.idle_checked = 0.0
        self.last_activity = time.time()  # last time something other than idle screens showed
        self.started = time.time()
        self._gif: tuple[float, bytes] | None = None

    @staticmethod
    def current_effect(anim: dict, t: float) -> tuple[int, list]:
        """Which built-in animation to play now: cycles through the picked ones.

        Switching is a tiny command to the frame - no image is ever uploaded.
        """
        picks = [int(e) for e in (anim.get("effects") or [anim.get("effect", 1)])] or [1]
        step = int(t // max(60, 60 * float(anim.get("cycle_minutes", 3))))
        cols = [hex_to_rgb(c) for c in anim.get("colors") or ["#ff2d75", "#00c8ff"]]
        k = step % len(cols)
        return picks[step % len(picks)], cols[k:] + cols[:k]  # rotate colors for variety

    def idle_gif(self) -> bytes | None:
        try:
            m = GIF_PATH.stat().st_mtime
        except OSError:
            return None
        if not self._gif or self._gif[0] != m:
            self._gif = (m, GIF_PATH.read_bytes())
        return self._gif[1]

    def colors(self, cfg: dict) -> dict:
        c = dict(R.DEFAULT_COLORS)
        for k, v in (cfg["display"].get("colors") or {}).items():
            c[k] = hex_to_rgb(v, c.get(k, (200, 200, 200)))
        return c

    # ---- environment ------------------------------------------------------
    async def _refresh_idle(self) -> None:
        """Seconds since your last keyboard/mouse input (None if the OS can't tell)."""
        if time.time() - self.idle_checked > 10:
            self.idle_checked = time.time()
            self.idle_secs = await asyncio.to_thread(user_idle_seconds)

    async def _away(self, care: dict) -> bool:
        if care.get("away_action", "none") == "none":
            return False
        return self.idle_secs is not None and self.idle_secs >= 60 * float(care.get("away_minutes", 10))

    # ---- main loop --------------------------------------------------------
    async def run(self) -> None:
        while True:
            cfg = self.get_cfg()
            try:
                await self.tick(cfg)
            except Exception:  # noqa: BLE001
                log.exception("display update failed")
            self.state.changed.clear()
            try:
                await asyncio.wait_for(self.state.changed.wait(),
                                       timeout=max(0.5, float(cfg["display"]["refresh_seconds"])))
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(0.3)  # coalesce bursts of changes

    async def tick(self, cfg: dict) -> None:
        if self.display.paused():  # stepped aside for the iDotMatrix app
            self.state.screen = "paused (iDotMatrix app can connect)"
            self.state.frame_mode = {"off": False, "paused": True}
            return
        care = cfg["care"]
        R.STYLE["border"] = max(0.2, min(1.0, float(care.get("border_brightness", 60)) / 100))
        now = datetime.now().astimezone()
        t = time.time()
        quiet = in_quiet(cfg["display"]["quiet"], now)
        await self._refresh_idle()
        away = await self._away(care)

        name, img = self.pick(cfg, now, quiet)
        urgent = name in URGENT
        if name.split()[0] not in IDLE_ORDER and not name.startswith("animation"):
            self.last_activity = t

        # --- power + brightness -------------------------------------------
        off = (away and care.get("away_action") == "off") or (quiet and care.get("night_action") == "off")
        manual = getattr(self.state, "manual_off", False)  # "Turn frame off" in the tray menu
        if manual and name != "alarm":
            await self.display.power(False)
            self.state.frame_mode = {"off": True, "manual": True, "away": away, "quiet": quiet, "brightness": 0}
            self.state.screen = "off (turned off)"
            return
        if off and urgent and (name == "alarm" or care.get("wake_for_alerts", True)):
            off = False  # light up for the alert, then go dark again
        cap = int(care.get("max_brightness", 70))
        if quiet:
            want = int(cfg["display"]["quiet"]["brightness"])
        elif away and care.get("away_action") == "dim":
            want = int(care.get("away_brightness", 10))
        else:
            want = int(cfg["device"]["brightness"])
        if name == "alarm":
            want = max(want, int(cfg["device"]["brightness"]))  # alarm must be visible
        want = max(5, min(want, cap))
        self.state.frame_mode = {"off": off, "away": away, "quiet": quiet, "brightness": want}
        if off:
            await self.display.power(False)
            self.state.screen = "off (away)" if away else "off (night)"
            return
        await self.display.power(True)
        if want != self.brightness:
            await self.display.set_brightness(want)
            self.brightness = want

        # --- idle animation: built-in effect (no uploads) or your GIF (uploaded once) ----
        if name.startswith("animation"):
            anim = cfg["display"].get("idle_animation", {})
            gif = self.idle_gif() if anim.get("source") == "gif" else None
            if anim.get("source") == "own":
                # step back: the frame plays its own GIF (set with the iDotMatrix app) - nothing uploaded
                await self.display.show_own()
                preview = R.card_text([("FRAME'S", (200, 200, 210)), ("OWN GIF", (40, 215, 90)),
                                       ("IDOT APP", (120, 120, 140))], (40, 215, 90))
            elif gif:
                await self.display.show_gif(gif)
                from io import BytesIO

                from PIL import Image

                preview = Image.open(BytesIO(gif)).convert("RGB")
            else:
                style, cols = self.current_effect(anim, t)
                await self.display.show_effect(style, cols)
                preview = R.effect_preview(style, cols, t)
            self.state.screen = name
            self.state.frame_png = R_png(preview)
            self.last_screen = "animation"
            return

        # --- built-in clock: no image uploads at all -----------------------
        if name == "clock" and cfg["display"]["screen_opts"].get("clock", {}).get("native"):
            o = cfg["display"]["screen_opts"]["clock"]
            if await self.display.show_native_clock(o.get("native_style", 0), o.get("show_date", True),
                                                    cfg["device"].get("hour24", False),
                                                    self.colors(cfg)["clock"]):
                self.last_upload, self.last_screen = t, name
            self.state.screen = "clock (built-in)"
            self.state.frame_png = R_png(img)
            return

        # --- update budget -----------------------------------------------------
        gap = UPDATE_MODES.get(care.get("update_mode", "gentle"), 15)
        warming_up = t - self.started < 30  # first data (weather, CPU...) arrives - show it right away
        if urgent or warming_up or name != self.last_screen or t - self.last_upload >= gap:
            if await self.display.show(img):
                self.last_upload = t
            self.last_screen = name
        self.state.screen = name

    # ---- choosing the screen ------------------------------------------------
    def pick(self, cfg: dict, now: datetime, quiet: bool):
        d = cfg["display"]
        h24 = cfg["device"].get("hour24", False)
        colors = self.colors(cfg)
        opts = d.get("screen_opts", {})
        t = time.time()

        if self.state.forced and t < self.state.forced[1]:
            name = self.state.forced[0]
            if name == "animation":
                return "animation (preview)", None
            return f"{name} (preview)", render_demo(name, colors, h24, now, opts)

        for item in d["priority"]:
            if not item.get("on", True):
                continue
            p = item["id"]
            if p == "alarm" and self.state.alarm.get("ringing"):
                return "alarm", R.card_alarm(self.state.alarm, now, colors["alarm"], h24, opts.get("alarm"))

            if p == "alert":
                a = self._current_alert(cfg, quiet, t)
                if a:
                    o = opts.get(a.kind, {})
                    remaining = (self.alert_until - t) / max(1, self.alert_len)
                    age = R.age_text(t - a.created) if a.kind == "slack" else None
                    layout = o.get("layout", "detail") if a.kind == "mail" else "detail"
                    return a.kind, R.card_message(a.icon, a.color or colors[a.kind], a.sender, a.text, now,
                                                  remaining, h24, badge=a.badge, age=age, layout=layout,
                                                  show_text=o.get("show_text", True))

            if p == "meeting" and cfg["calendar"].get("enabled"):
                window = timedelta(minutes=int(d.get("meeting_window_minutes", 15)))
                for m in self.state.meetings:
                    if timedelta(seconds=-60) < m["start"] - now <= window:
                        return "meeting", R.card_meeting(m, now, colors["meeting"], h24,
                                                         int(d.get("meeting_window_minutes", 15)),
                                                         opts.get("meeting"))

            if p == "music" and cfg["music"].get("enabled") and self.state.music:
                m = dict(self.state.music)
                if t - m.get("updated", 0) < 20:
                    if m.get("playing"):
                        m["position"] = (m.get("position") or 0) + (t - m["updated"])
                        if m.get("duration"):
                            m["position"] = min(m["position"], m["duration"])
                    return "music", R.card_music(m, now, colors["music"], h24, opts.get("music"))

            if p == "render" and cfg["render"].get("enabled") and self.state.render:
                return "render", R.card_render(self.state.render, now, colors["render"], opts.get("render"))

            if p == "idle":
                return self._idle(cfg, now, colors, h24, t)
        return self._idle(cfg, now, colors, h24, t)

    def _current_alert(self, cfg: dict, quiet: bool, t: float) -> Alert | None:
        d = cfg["display"]
        if self.alert and t < self.alert_until:
            return self.alert
        self.alert = None
        q = self.state.alerts
        if not q:
            return None
        if quiet and not d["quiet"].get("alerts"):
            q.clear()  # counts still update; no pop-ups at night
            return None
        if len(q) > 3:  # burst: one summary instead of a long queue
            kinds = sorted({a.kind.upper() for a in q})
            n = len(q)
            q.clear()
            self.alert = Alert("phone", "bell", None, f"{n} NEW", " ".join(kinds))
        else:
            self.alert = q.popleft()
        o = d.get("screen_opts", {}).get(self.alert.kind, {})
        self.alert_len = max(3, int(o.get("seconds") or d.get("alert_seconds", 20)))
        self.alert_until = t + self.alert_len
        return self.alert

    def _idle(self, cfg, now, colors, h24, t):
        d = cfg["display"]
        opts = d.get("screen_opts", {})
        enabled = d.get("idle_screens", {})
        max_age = float(opts.get("notifications", {}).get("max_age_hours", 2)) * 3600
        recent = [n for n in self.state.notifications if t - n["time"] < max_age]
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

        # Animation: by default only once you've left the PC (no keyboard/mouse for a few
        # minutes); while you're using it you get the clock / weather / PC screens.
        anim = d.get("idle_animation", {})
        src = anim.get("source", "off")
        wait = 60 * float(anim.get("start_after_minutes", 2))
        if anim.get("trigger", "away") == "away" and self.idle_secs is not None:
            quiet_for = min(self.idle_secs, t - self.last_activity)  # away AND nothing happening
        else:  # "nothing happening" mode, or the OS can't report keyboard/mouse activity
            quiet_for = t - self.last_activity
        if src != "off" and quiet_for >= wait and (src in ("effect", "own") or self.idle_gif()):
            if anim.get("when") == "only":
                return "animation", None
            anim_s = 60 * float(anim.get("anim_minutes", 5))
            rot_s = len(avail) * max(5, int(d.get("idle_seconds", 20)))
            if (quiet_for - wait) % (anim_s + rot_s) < anim_s:
                return "animation", None

        if t >= self.idle_switch:
            self.idle_idx += 1
            self.idle_switch = t + max(5, int(d.get("idle_seconds", 20)))
        name = avail[self.idle_idx % len(avail)]
        weather = self.state.weather if cfg["weather"].get("enabled") else None
        pc = self.state.pc if cfg["pc"].get("enabled") else None
        c = colors[name]
        online = self.state.device.get("status") in ("connected", "preview")
        if name == "clock":
            return name, R.card_clock(now, weather, pc, c, h24, online, opts.get("clock"))
        if name == "weather_pc":
            return name, R.card_weather_pc(weather, pc, c, opts.get("weather_pc"))
        if name == "pc":
            return name, R.card_pc(pc, c, opts.get("pc"))
        if name == "apps":
            return name, R.card_apps(self.state.apps, c)
        if name == "notifications":
            return name, R.card_notifications(recent, now, c, h24)
        return name, R.card_unread(self.state.unread_rows(), c)


def R_png(img) -> bytes:
    from .display import png_bytes

    return png_bytes(img)
