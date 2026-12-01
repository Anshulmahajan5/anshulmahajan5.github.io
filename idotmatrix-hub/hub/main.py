"""iDotMatrix Hub - weather, mail, Slack and phone notifications on a 32x32 frame.

Run:  python -m hub                 (uses ./config.toml)
      python -m hub --preview       (no device; writes images to ./preview/)
      python -m hub --scan          (list nearby iDotMatrix frames)
      python -m hub --test-alert    (send one demo alert, then exit)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import tomllib
from datetime import datetime, time as dtime
from pathlib import Path

from . import render
from .display import BleDisplay, Display, PreviewDisplay
from .state import Alert, HubState

log = logging.getLogger("hub")


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
def load_config(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"Config file {path} not found. Copy config.example.toml to config.toml and edit it.")
    with path.open("rb") as f:
        return tomllib.load(f)


def _parse_hhmm(s: str) -> dtime:
    h, m = s.strip().split(":")
    return dtime(int(h), int(m))


def in_quiet_hours(cfg: dict, now: datetime) -> bool:
    rng = cfg.get("quiet_hours", "")
    if not rng:
        return False
    start, end = (_parse_hhmm(x) for x in rng.split("-"))
    t = now.time()
    return (start <= t < end) if start < end else (t >= start or t < end)


# --------------------------------------------------------------------------
# Display loop
# --------------------------------------------------------------------------
async def display_loop(state: HubState, display: Display, cfg: dict) -> None:
    dcfg = cfg.get("display", {})
    hour24 = dcfg.get("hour24", True)
    rotate = max(5, int(dcfg.get("rotate_seconds", 10)))
    alert_seconds = max(3, int(dcfg.get("alert_seconds", 12)))
    brightness = int(dcfg.get("brightness", 60))
    quiet_brightness = int(dcfg.get("quiet_brightness", 10))
    alerts_when_quiet = dcfg.get("alerts_during_quiet_hours", False)
    max_chars = int(dcfg.get("alert_max_chars", 48))
    scroll_step = int(dcfg.get("scroll_step", 2))

    await display.show_image(render.render_text_card([("HUB", (60, 200, 90)), ("READY", (200, 200, 200))]))
    await asyncio.sleep(2)

    quiet_now: bool | None = None
    view = "home"
    next_rotate = asyncio.get_running_loop().time() + rotate

    while True:
        now = datetime.now()
        quiet = in_quiet_hours(dcfg, now)
        if quiet != quiet_now:
            await display.set_brightness(quiet_brightness if quiet else brightness)
            quiet_now = quiet

        # ---- alerts take priority -----------------------------------------
        if not state.alerts.empty():
            pending = []
            while not state.alerts.empty():
                pending.append(state.alerts.get_nowait())
            if quiet and not alerts_when_quiet:
                pending = []  # counters still update; just no animation at night
            if len(pending) > 3:
                # A burst (e.g. 20 emails at once): show a single summary alert.
                pending = [Alert("NEW", "bell", (255, 200, 0), f"{len(pending)} NEW",
                                 ", ".join(sorted({a.source for a in pending})))]
            for a in pending:
                frames, durations = render.render_alert(
                    a.source, a.icon, a.color, a.sender, a.message,
                    step=scroll_step, max_chars=max_chars,
                )
                await display.show_animation(frames, durations)
                play_s = sum(durations) / 1000
                await asyncio.sleep(min(30, max(alert_seconds, play_s)))
            view, next_rotate = "home", asyncio.get_running_loop().time() + rotate
            continue

        # ---- normal rotation: home <-> summary (only when something is unread)
        rows = state.summary_rows()
        loop_t = asyncio.get_running_loop().time()
        if loop_t >= next_rotate:
            view = "summary" if (view == "home" and rows) else "home"
            next_rotate = loop_t + (rotate if view == "summary" else rotate * 3)
        if view == "summary" and not rows:
            view = "home"

        if view == "home":
            img = render.render_home(now, state.weather, state.badges(), hour24=hour24)
        else:
            img = render.render_summary(rows)
        await display.show_image(img)

        # Sleep until: next minute, next rotation, or something changed.
        secs_to_minute = 60 - now.second + 0.2
        timeout = max(0.5, min(secs_to_minute, next_rotate - asyncio.get_running_loop().time()))
        state.changed.clear()
        try:
            await asyncio.wait_for(state.changed.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass


# --------------------------------------------------------------------------
# Entrypoint
# --------------------------------------------------------------------------
async def _supervise(name: str, coro) -> None:
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("%s crashed", name)


async def amain(args: argparse.Namespace) -> None:
    if args.scan:
        from idotmatrix import ConnectionManager

        print("Scanning for 10 s ...")
        found = await ConnectionManager.scan()
        print("\n".join(found) if found else "No iDotMatrix frames found (names start with IDM-).")
        return

    cfg = load_config(Path(args.config))
    dev = cfg.get("device", {})
    display: Display = PreviewDisplay() if args.preview else BleDisplay(dev.get("address"))
    await display.start()
    state = HubState()

    if args.test_alert:
        frames, durations = render.render_alert(
            "TEST", "bell", (255, 200, 0), "Hub", "Hello from your iDotMatrix hub!")
        await display.show_animation(frames, durations)
        await asyncio.sleep(sum(durations) / 1000 + 1)
        await display.stop()
        return

    tasks = [asyncio.create_task(_supervise("display", display_loop(state, display, cfg)))]
    sources = {
        "weather": "hub.sources.weather",
        "mail": "hub.sources.mail",
        "slack": "hub.sources.slack",
        "webhook": "hub.sources.webhook",
    }
    import importlib

    for name, module in sources.items():
        scfg = cfg.get(name, {})
        if scfg.get("enabled", False):
            mod = importlib.import_module(module)
            tasks.append(asyncio.create_task(_supervise(name, mod.run(state, scfg))))
            log.info("enabled source: %s", name)
    try:
        await asyncio.gather(*tasks)
    finally:
        await display.stop()


def main() -> None:
    p = argparse.ArgumentParser(description="iDotMatrix notification hub")
    p.add_argument("--config", default="config.toml")
    p.add_argument("--preview", action="store_true", help="no device; write frames to ./preview/")
    p.add_argument("--scan", action="store_true", help="list nearby iDotMatrix devices")
    p.add_argument("--test-alert", action="store_true", help="show one demo alert and exit")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("bleak", "slack_sdk", "aiohttp.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
