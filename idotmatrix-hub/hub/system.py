"""OS helpers: keep the computer awake, play an alarm sound, find the LAN IP."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys

log = logging.getLogger("hub.system")
_awake_proc: subprocess.Popen | None = None


def keep_awake(enable: bool) -> str:
    """Stop the computer from going to sleep while the app runs.

    Returns a short human-readable status.
    """
    global _awake_proc
    try:
        if sys.platform == "win32":
            import ctypes

            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if enable else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
            return "on" if enable else "off"
        if _awake_proc and _awake_proc.poll() is None:
            _awake_proc.terminate()
            _awake_proc = None
        if not enable:
            return "off"
        if sys.platform == "darwin":
            _awake_proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            return "on"
        if shutil.which("systemd-inhibit"):
            _awake_proc = subprocess.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=Pixel Hub",
                 "--why=LED frame alarm", "sleep", "infinity"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "on"
        return "unsupported"
    except Exception as exc:  # noqa: BLE001
        log.warning("keep-awake failed: %s", exc)
        return "failed"


def play_alarm_sound() -> None:
    """One short alarm chirp (blocking, ~1 s). Best effort on every OS."""
    try:
        if sys.platform == "win32":
            import winsound

            for f in (880, 1175, 880, 1175):
                winsound.Beep(f, 180)
            return
        if sys.platform == "darwin":
            subprocess.run(["afplay", "/System/Library/Sounds/Glass.aiff"], timeout=5)
            return
        for cmd in (["paplay", "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"],
                    ["canberra-gtk-play", "-i", "alarm-clock-elapsed"]):
            if shutil.which(cmd[0]):
                subprocess.run(cmd, timeout=5, stderr=subprocess.DEVNULL)
                return
        sys.stdout.write("\a")
        sys.stdout.flush()
    except Exception as exc:  # noqa: BLE001
        log.debug("alarm sound failed: %s", exc)


AUTOSTART_NAME = "PixelHub"


def autostart_command(minimized: bool = True) -> str:
    """How Windows should start Pixel Hub at sign-in (no console window)."""
    from pathlib import Path

    flag = " --minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"{flag}'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    launcher = Path(__file__).resolve().parent.parent / "PixelHub.pyw"
    return f'"{pyw if pyw.exists() else sys.executable}" "{launcher}"{flag}'


def set_autostart(enable: bool, minimized: bool = True) -> str:
    """Start Pixel Hub when you sign in to Windows (per-user, no admin needed)."""
    if sys.platform != "win32":
        return "only on Windows for now"
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        with key:
            if enable:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, autostart_command(minimized))
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return "on" if enable else "off"
    except Exception as exc:  # noqa: BLE001
        log.warning("could not change start-with-Windows: %s", exc)
        return f"failed: {exc}"


def lan_ip() -> str:
    """This computer's IP on the local network (what the phone should call)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packets are sent
        return s.getsockname()[0]
    except Exception:  # noqa: BLE001
        return "127.0.0.1"
    finally:
        s.close()


def set_low_priority(enable: bool = True) -> str:
    """Run Pixel Hub below normal priority so it never slows down renders or games."""
    try:
        import psutil

        p = psutil.Process()
        if sys.platform == "win32":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if enable else psutil.NORMAL_PRIORITY_CLASS)
        else:
            if enable:
                p.nice(10)
        return "low" if enable else "normal"
    except Exception as exc:  # noqa: BLE001
        log.debug("could not change priority: %s", exc)
        return "unchanged"


def user_idle_seconds() -> float | None:
    """Seconds since the last keyboard/mouse input, or None if unknown."""
    try:
        if sys.platform == "win32":
            import ctypes

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

            info = LASTINPUTINFO()
            info.cbSize = ctypes.sizeof(info)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0
        if sys.platform == "darwin":
            out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4", "-r", "-k", "HIDIdleTime"],
                                 capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                if "HIDIdleTime" in line:
                    return int(line.split("=")[-1].strip()) / 1e9
            return None
        if shutil.which("xprintidle"):
            out = subprocess.run(["xprintidle"], capture_output=True, text=True, timeout=5).stdout.strip()
            return int(out) / 1000.0
    except Exception as exc:  # noqa: BLE001
        log.debug("idle detection failed: %s", exc)
    return None


def http_session(timeout: float = 20):
    """aiohttp session that works on more networks.

    - trust_env: uses the computer's proxy settings (offices, VPNs, security software)
    - certifi: bundled HTTPS certificates (fixes CERTIFICATE_VERIFY_FAILED, common with
      the python.org installer on macOS)
    """
    import ssl

    import aiohttp

    ctx = ssl.create_default_context()  # the computer's own certificates (+ SSL_CERT_FILE)
    try:
        import certifi

        ctx.load_verify_locations(cafile=certifi.where())  # plus the bundled ones
    except Exception:  # noqa: BLE001
        pass
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), trust_env=True,
                                 connector=aiohttp.TCPConnector(ssl=ctx))
