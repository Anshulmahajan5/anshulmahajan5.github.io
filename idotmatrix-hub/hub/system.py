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
