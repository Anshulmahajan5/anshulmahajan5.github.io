"""Pixel Hub as a desktop app: its own window, a tray icon, start with Windows.

    PixelHub.exe                 (built app)  or  pythonw PixelHub.pyw  (from source)
    --minimized                  start in the tray only (used by "Start with Windows")
    --preview                    no frame needed
    --selftest                   check the app works, write data/selftest.txt, exit

Threads: the Pixel Hub engine runs its own asyncio loop in a background thread;
the window (pywebview) owns the main thread; the tray icon runs detached.
Closing the window hides it to the tray - Pixel Hub keeps driving the frame.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
import urllib.request
import webbrowser

from . import config as C

log = logging.getLogger("hub.desktop")


# ---------------------------------------------------------------------------- helpers
def _quiet_stdio() -> None:
    """A windowed app has no console: give print() somewhere harmless to go."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _setup_logging(verbose: bool):
    from .state import UILogHandler

    C.DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(C.DATA_DIR / "pixelhub.log", maxBytes=1_000_000, backupCount=2,
                                              encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    ui = UILogHandler()
    ui.setLevel(logging.INFO)
    root.addHandler(ui)
    for noisy in ("bleak", "slack_sdk", "aiohttp.access", "googleapiclient", "google_auth_oauthlib", "pywebview"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return ui


def _http(path: str, port: int, data: bytes | None = None, timeout: float = 2):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _already_running(port: int) -> bool:
    """If this version of Pixel Hub is already open, bring its window up instead."""
    try:
        meta = json.loads(_http("/api/meta", port))
        if "screens" not in meta:
            return False
        _http("/api/window/show", port, b"{}")
        return True
    except Exception:  # noqa: BLE001 - not running, or an older version without /api/window/show
        return False


def _tray_image():
    """The app icon, drawn in pixels (no image files needed)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 61, 61), radius=12, fill=(10, 12, 20, 255), outline=(60, 110, 235, 255), width=3)
    colors = [(170, 70, 235), (30, 170, 235), (40, 215, 90)]
    for i in range(3):
        for j in range(3):
            c = colors[(i + j) % 3]
            x, y = 13 + j * 14, 13 + i * 14
            d.rectangle((x, y, x + 10, y + 10), fill=c + (255,))
    return img


# ---------------------------------------------------------------------------- engine thread
class Engine:
    """Runs the normal Pixel Hub in a background thread."""

    def __init__(self, preview: bool, ui_handler) -> None:
        from .app import Hub

        self.loop = asyncio.new_event_loop()
        self.hub = None
        self.error: BaseException | None = None
        self._preview = preview
        self._ui = ui_handler
        self._Hub = Hub
        self.thread = threading.Thread(target=self._run, name="pixelhub-engine", daemon=True)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.hub = self._Hub(self._preview, self._ui)
            self.loop.run_until_complete(self.hub.run(open_browser=False))
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            log.exception("Pixel Hub engine stopped")

    def start(self, timeout: float = 45) -> int:
        self.thread.start()
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.error:
                raise RuntimeError(f"Pixel Hub could not start: {self.error}")
            if self.hub is not None:
                try:
                    _http("/api/meta", self.hub.port, timeout=1)
                    return self.hub.port
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(0.25)
        raise RuntimeError("Pixel Hub took too long to start - see data/pixelhub.log")

    def call(self, coro, wait: float = 0):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        if wait:
            try:
                return fut.result(wait)
            except Exception:  # noqa: BLE001
                return None
        return fut

    def stop(self) -> None:
        if not self.hub:
            return
        from .system import keep_awake

        self.call(self.hub.shutdown(), wait=8)  # hand the frame back, then disconnect
        keep_awake(False)


# ---------------------------------------------------------------------------- selftest
def selftest(ui_handler) -> int:
    """Start everything without a window and check it works (used by the Windows build)."""
    lines, ok = [], True

    def check(name, fn):
        nonlocal ok
        try:
            res = fn()
            lines.append(f"PASS {name}{(': ' + str(res)) if res not in (None, True) else ''}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {name}: {exc!r}")

    check("import idotmatrix", lambda: __import__("idotmatrix") and None)
    check("import bleak", lambda: __import__("bleak") and None)
    check("import google calendar", lambda: __import__("googleapiclient.discovery") and None)
    check("import slack", lambda: __import__("slack_sdk.socket_mode.aiohttp") and None)
    check("import psutil", lambda: __import__("psutil") and None)
    if sys.platform == "win32":
        check("import window (pywebview)", lambda: __import__("webview") and None)
        check("import tray (pystray)", lambda: __import__("pystray") and None)
        check("import Windows media", lambda: __import__("winrt.windows.media.control") and None)

        def notif():
            from winrt.windows.ui.notifications.management import UserNotificationListener

            return f"notification access = {UserNotificationListener.current.get_access_status().name}"

        check("Windows notifications", notif)
    eng = Engine(preview=True, ui_handler=ui_handler)
    port = None

    def start():
        nonlocal port
        port = eng.start()
        return f"control panel on port {port}"

    check("start Pixel Hub", start)
    if port:
        time.sleep(4)
        check("control panel page", lambda: len(_http("/", port, timeout=5)) > 1000 or "page too small")
        check("live state", lambda: json.loads(_http("/api/state", port, timeout=5))["screen"] or "no screen")
        check("frame preview", lambda: _http("/api/frame.png", port, timeout=5)[:4] == b"\x89PNG" or "not a PNG")
        check("screen previews", lambda: _http("/api/screen/mail.png", port, timeout=5)[:4] == b"\x89PNG" or "bad")
        check("Blender add-on bundled", lambda: b"bl_info" in _http("/extras/blender_pixelhub.py", port, timeout=5)
              or "missing")
    report = "\n".join(lines) + f"\nRESULT {'OK' if ok else 'FAILED'}\n"
    (C.DATA_DIR / "selftest.txt").write_text(report, encoding="utf-8")
    sys.stdout.write(report)
    return 0 if ok else 1


# ---------------------------------------------------------------------------- main
def main() -> None:
    p = argparse.ArgumentParser(description="Pixel Hub desktop app")
    p.add_argument("--minimized", action="store_true", help="start in the tray")
    p.add_argument("--preview", action="store_true", help="run without a frame")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    _quiet_stdio()
    ui_handler = _setup_logging(args.verbose)

    if args.selftest:
        code = selftest(ui_handler)
        os._exit(code)

    cfg = C.load()
    if _already_running(int(cfg["system"]["ui_port"])):
        return  # the open Pixel Hub just showed its window

    engine = Engine(args.preview, ui_handler)
    try:
        port = engine.start()
    except Exception as exc:  # noqa: BLE001
        _fatal(str(exc))
        return
    hub = engine.hub
    url = f"http://127.0.0.1:{port}/?app=1"
    state = {"quitting": False, "told_tray": False}

    try:
        import webview  # pywebview: a real app window (Edge WebView2 on Windows)
    except Exception:  # noqa: BLE001
        webview = None
        log.warning("app window not available - using the browser instead")

    window = None
    if webview:
        window = webview.create_window(
            "Pixel Hub", url, width=1320, height=880, min_size=(980, 640),
            hidden=args.minimized,
            background_color="#05060a", text_select=True)

    def show_window():
        if window:
            window.show()
            try:
                window.restore()
            except Exception:  # noqa: BLE001
                pass
        else:
            webbrowser.open(url)

    hub.on_show_window = show_window

    # ---- tray ----------------------------------------------------------------
    icon = None
    try:
        import pystray

        def act(name):
            def run(*_):
                if name in ("frame_off", "frame_on"):
                    hub.state.manual_off = name == "frame_off"
                if name == "test_alert":
                    from .state import Alert

                    engine.loop.call_soon_threadsafe(
                        hub.state.push_alert, Alert("phone", "bell", None, "Pixel Hub", "This is a test alert"))
                engine.loop.call_soon_threadsafe(hub.state.poke)
            return run

        def refresh_menu_soon():
            def later():
                time.sleep(1.5)
                if icon:
                    icon.update_menu()
            threading.Thread(target=later, daemon=True).start()

        def pause_for_phone(*_):
            engine.call(hub.pause_for_phone())
            refresh_menu_soon()
            if icon:
                try:
                    icon.notify("Pixel Hub let go of the frame. Open the iDotMatrix app now. "
                                "Use 'Resume Pixel Hub' in this menu when you're done.", "Pixel Hub")
                except Exception:  # noqa: BLE001
                    pass

        def resume(*_):
            engine.loop.call_soon_threadsafe(hub.display.resume)
            refresh_menu_soon()

        def toggle_autostart(*_):
            new = json.loads(json.dumps(hub.cfg))
            new["system"]["autostart"] = not new["system"].get("autostart")
            engine.loop.call_soon_threadsafe(hub.update_config, C.masked(new))

        def quit_app(*_):
            state["quitting"] = True
            engine.stop()
            if icon:
                icon.stop()
            if window:
                try:
                    window.destroy()
                except Exception:  # noqa: BLE001
                    pass
            os._exit(0)

        menu = pystray.Menu(
            pystray.MenuItem("Open Pixel Hub", lambda *_: show_window(), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Frame on", act("frame_on"), checked=lambda _: not hub.state.manual_off, radio=True),
            pystray.MenuItem("Frame off", act("frame_off"), checked=lambda _: hub.state.manual_off, radio=True),
            pystray.MenuItem("Send a test alert", act("test_alert")),
            pystray.MenuItem("Let the iDotMatrix app connect", pause_for_phone,
                             visible=lambda _: not hub.display.paused()),
            pystray.MenuItem("Resume Pixel Hub (take the frame back)", resume,
                             visible=lambda _: hub.display.paused()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Start with Windows", toggle_autostart,
                             checked=lambda _: bool(hub.cfg["system"].get("autostart")),
                             visible=sys.platform == "win32"),
            pystray.MenuItem("Quit Pixel Hub", quit_app),
        )
        icon = pystray.Icon("PixelHub", _tray_image(), "Pixel Hub", menu)
        icon.run_detached()
        hub.on_config_saved = lambda: icon.update_menu()
    except Exception as exc:  # noqa: BLE001
        log.warning("tray icon not available: %s", exc)

    # ---- window ----------------------------------------------------------------
    if window is None:
        if not args.minimized:
            webbrowser.open(url)
        while True:  # keep the process alive (engine + tray run in other threads)
            time.sleep(3600)

    def on_closing():
        if state["quitting"] or icon is None:
            engine.stop()
            os._exit(0)
        window.hide()  # keep running in the tray
        if not state["told_tray"] and icon is not None:
            state["told_tray"] = True
            try:
                icon.notify("Pixel Hub is still running and driving your frame. "
                            "Click the tray icon to open it, or right-click -> Quit.", "Pixel Hub")
            except Exception:  # noqa: BLE001
                pass
        return False  # cancel the close

    window.events.closing += on_closing
    webview.settings["ALLOW_DOWNLOADS"] = True  # e.g. the Blender add-on link
    storage = C.DATA_DIR / "webview"
    webview.start(private_mode=False, storage_path=str(storage))
    engine.stop()
    os._exit(0)


def _fatal(message: str) -> None:
    log.error(message)
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "Pixel Hub", 0x10)
    except Exception:  # noqa: BLE001
        sys.stderr.write(message + "\n")
