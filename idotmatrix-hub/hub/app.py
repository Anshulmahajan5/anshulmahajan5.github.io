"""Pixel Hub - turns an iDotMatrix 32x32 frame into a desk dashboard.

    python -m hub              start (opens the control panel in your browser)
    python -m hub --preview    run without a frame (see it in the control panel)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import webbrowser

from . import config as C
from .display import BleDisplay, PreviewDisplay
from .procscan import ProcessScanner
from .screens import Director
from .sources import gcal, mail, media, pcnotify, pcstats, phone, render_watch, slack, weather
from .state import HubState, UILogHandler
from .sources.render_watch import RenderTracker
from .system import keep_awake, set_low_priority

log = logging.getLogger("hub")

SOURCES = {
    "weather": weather.run,
    "pc": pcstats.run,
    "music": media.run,
    "render": render_watch.run,
    "mail": mail.run,
    "slack": slack.run,
    "phone": phone.run,
    "pc_notify": pcnotify.run,
}


class Hub:
    def __init__(self, preview: bool, log_handler: UILogHandler) -> None:
        self.cfg = C.load()
        self._normalize()
        self.state = HubState()
        self.logs = log_handler
        self.preview = preview
        self.display = PreviewDisplay(self.state) if preview else BleDisplay(self.state, self.cfg["device"]["address"])
        self.director = Director(self.state, self.display, lambda: self.cfg)
        self.calendar = gcal.CalendarService(self.state, lambda: self.cfg)
        self.tracker = RenderTracker(self.state)
        self.scanner = ProcessScanner(self.state, lambda: self.cfg)
        self.priority = "normal"
        self.port = int(self.cfg["system"]["ui_port"])
        self.on_show_window = None  # set by the desktop app: brings its window to the front
        self.on_config_saved = None
        self.tasks: dict[str, tuple[asyncio.Task, str]] = {}
        self.awake = "off"

    def _normalize(self) -> None:
        pr = [p for p in self.cfg["display"]["priority"] if isinstance(p, dict) and "id" in p]
        have = {p["id"] for p in pr}
        pr += [p for p in C.DEFAULTS["display"]["priority"] if p["id"] not in have]
        self.cfg["display"]["priority"] = pr

    # ---- sources -------------------------------------------------------
    def apply_sources(self) -> None:
        for name, fn in SOURCES.items():
            section = {**self.cfg.get(name, {}), "_perf": self.cfg["system"].get("performance", "eco")}
            sig = json.dumps(section, sort_keys=True, default=str)
            running = self.tasks.get(name)
            if running and (not section.get("enabled") or running[1] != sig or running[0].done()):
                running[0].cancel()
                del self.tasks[name]
                self._clear_source(name)
            if section.get("enabled") and name not in self.tasks:
                self.tasks[name] = (asyncio.create_task(self._supervise(name, fn(self.state, section))), sig)
                log.info("started: %s", name)

    def _clear_source(self, name: str) -> None:
        s = self.state
        for k in [k for k in s.source_status if k == name or k.startswith(name + ":")]:
            del s.source_status[k]
        if name == "weather":
            s.weather = None
        elif name == "pc":
            s.pc, s.apps = {}, []
        elif name == "music":
            s.music = None
        elif name == "render":
            s.render = None
        elif name == "pc_notify":
            for k in [k for k in s.counters if k.startswith("pcn:")]:
                del s.counters[k]
        elif name in ("mail", "slack"):
            for k in [k for k in s.counters if k.startswith(name)]:
                del s.counters[k]

    async def _supervise(self, name: str, coro) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("%s stopped with an error", name)

    # ---- config --------------------------------------------------------
    def update_config(self, new: dict) -> None:
        old = self.cfg
        merged = C.deep_merge(C.DEFAULTS, C.unmask(new, old))
        self.cfg = merged
        self._normalize()
        C.save(self.cfg)
        if self.cfg["device"]["address"] != old["device"]["address"]:
            self.display.set_address(self.cfg["device"]["address"])
        if self.cfg["system"]["keep_awake"] != old["system"]["keep_awake"]:
            self.awake = keep_awake(self.cfg["system"]["keep_awake"])
        if self.cfg["system"].get("low_priority") != old["system"].get("low_priority"):
            self.priority = set_low_priority(self.cfg["system"].get("low_priority", True))
        if (self.cfg["system"].get("autostart"), self.cfg["system"].get("start_minimized")) != \
                (old["system"].get("autostart"), old["system"].get("start_minimized")):
            from .system import set_autostart

            set_autostart(bool(self.cfg["system"].get("autostart")),
                          bool(self.cfg["system"].get("start_minimized", True)))
        if self.on_config_saved:
            self.on_config_saved()
        if self.cfg["calendar"] != old["calendar"]:
            self.calendar.check_now()
        self.apply_sources()
        self.state.poke()

    # ---- hand the frame back -------------------------------------------------
    def handback_args(self) -> dict:
        anim = self.cfg["display"].get("idle_animation", {})
        picks = anim.get("effects") or [anim.get("effect", 1)]
        return {
            "mode": self.cfg["system"].get("handback", "own"),
            "effect": int(picks[0]),
            "colors": [C.hex_to_rgb(c) for c in anim.get("colors") or ["#ff2d75", "#00c8ff"]],
            "clock_style": int(self.cfg["display"]["screen_opts"].get("clock", {}).get("native_style", 0)),
            "hour24": bool(self.cfg["device"].get("hour24")),
        }

    async def shutdown(self) -> None:
        """Pixel Hub is closing: give the frame back (e.g. to its own GIF), then let go of it."""
        try:
            await asyncio.wait_for(self.display.hand_back(**self.handback_args()), timeout=6)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not hand the frame back: %s", exc)
        await self.display.stop()

    async def pause_for_phone(self, minutes: float | None = None) -> None:
        minutes = self.cfg["system"].get("pause_minutes", 30) if minutes is None else minutes
        seconds = float("inf") if not minutes else 60 * float(minutes)
        log.info("stepping aside for the iDotMatrix app (%s)", "until resumed" if not minutes else f"{minutes} min")
        await self.display.pause(seconds, **self.handback_args())

    # ---- main ------------------------------------------------------------
    async def run(self, open_browser: bool) -> None:
        from .web import start_web

        from .single import claim_port

        port = await claim_port(int(self.cfg["system"]["ui_port"]))
        self.port = port
        await start_web(self, port)
        url = f"http://127.0.0.1:{port}"
        log.info("control panel: %s", url)
        if sys.stdout:
            print(f"\n  Pixel Hub is running. Control panel: {url}\n  (keep this window open)\n")
        if open_browser and self.cfg["system"].get("open_browser", True):
            webbrowser.open(url)
        if self.cfg["system"].get("keep_awake"):
            self.awake = keep_awake(True)
        if self.cfg["system"].get("low_priority", True):
            self.priority = set_low_priority(True)
        asyncio.create_task(self._supervise("display", self.display.run()))
        asyncio.create_task(self._supervise("calendar", self.calendar.run()))
        asyncio.create_task(self._supervise("processes", self.scanner.run()))
        self.apply_sources()
        try:
            await self.director.run()
        finally:
            await self.shutdown()
            keep_awake(False)


def main() -> None:
    p = argparse.ArgumentParser(description="Pixel Hub for iDotMatrix frames")
    p.add_argument("--preview", action="store_true", help="run without a frame")
    p.add_argument("--no-browser", action="store_true", help="don't open the control panel")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()

    handler = UILogHandler()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    handler.setLevel(logging.INFO)
    logging.getLogger().addHandler(handler)
    for noisy in ("bleak", "slack_sdk", "aiohttp.access", "googleapiclient", "google_auth_oauthlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        asyncio.run(Hub(args.preview, handler).run(open_browser=not args.no_browser))
    except KeyboardInterrupt:
        pass
