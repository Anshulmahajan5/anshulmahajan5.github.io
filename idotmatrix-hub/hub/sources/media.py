"""What's playing on this computer (Spotify, YouTube in a browser, Apple Music...).

- Windows: the system media controls (same info as the volume flyout).
  Needs the optional `winrt-*` packages from requirements.txt.
- macOS:   asks Spotify / Music via AppleScript (allow "Automation" when asked).
- Linux:   `playerctl` (MPRIS) - install with your package manager.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

from ..state import HubState

log = logging.getLogger("hub.music")

_MAC_SCRIPT = r'''
if application "Spotify" is running then
  tell application "Spotify"
    if player state is playing then
      return "playing||" & name of current track & "||" & artist of current track & "||" & (player position as text) & "||" & ((duration of current track) / 1000 as text)
    end if
  end tell
end if
if application "Music" is running then
  tell application "Music"
    if player state is playing then
      return "playing||" & name of current track & "||" & artist of current track & "||" & (player position as text) & "||" & (duration of current track as text)
    end if
  end tell
end if
return ""
'''


def _num(s: str) -> float:
    try:
        return float(s.strip().replace(",", "."))
    except ValueError:
        return 0.0


def _run(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()


def _mac() -> dict | None:
    out = _run(["osascript", "-e", _MAC_SCRIPT])
    if not out:
        return None
    status, title, artist, pos, dur = (out.split("||") + [""] * 5)[:5]
    return {"playing": status == "playing", "title": title, "artist": artist,
            "position": _num(pos), "duration": _num(dur)}


def _linux() -> dict | None:
    if not shutil.which("playerctl"):
        raise RuntimeError("install `playerctl` to show music on Linux")
    out = _run(["playerctl", "metadata", "--format",
                "{{status}}||{{title}}||{{artist}}||{{position}}||{{mpris:length}}"])
    if not out:
        return None
    status, title, artist, pos, length = (out.split("||") + [""] * 5)[:5]
    return {"playing": status == "Playing", "title": title, "artist": artist,
            "position": _num(pos) / 1e6, "duration": _num(length) / 1e6}


async def _windows() -> dict | None:
    from winrt.windows.media.control import (  # type: ignore
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )

    mgr = await Manager.request_async()
    session = mgr.get_current_session()
    if session is None:
        return None
    props = await session.try_get_media_properties_async()
    info = session.get_playback_info()
    tl = session.get_timeline_properties()
    playing = int(info.playback_status) == 4  # PLAYING
    pos = tl.position.total_seconds()
    dur = tl.end_time.total_seconds()
    try:  # timeline is only updated occasionally - extrapolate
        if playing and tl.last_updated_time:
            pos += (datetime.now(timezone.utc) - tl.last_updated_time).total_seconds()
    except Exception:  # noqa: BLE001
        pass
    return {"playing": playing, "title": props.title, "artist": props.artist,
            "position": min(pos, dur) if dur else pos, "duration": dur}


async def run(state: HubState, cfg: dict) -> None:
    from ..procscan import PERF

    base = PERF.get(cfg.get("_perf", "eco"), PERF["eco"])["music"]
    warned = False
    while True:
        try:
            if sys.platform == "win32":
                m = await _windows()
            elif sys.platform == "darwin":
                m = await asyncio.to_thread(_mac)
            else:
                m = await asyncio.to_thread(_linux)
            if m and (m["playing"] or cfg.get("show_paused")) and m.get("title"):
                m["updated"] = time.time()
                state.music = m
            else:
                state.music = None
                # nothing playing: check less often (macOS/Linux start a helper program each time)
                await asyncio.sleep(base if sys.platform == "win32" else base * 2)
        except ImportError:
            if not warned:
                log.warning("music: run `pip install -r requirements.txt` to enable Windows media info")
                warned = True
            state.music = None
            await asyncio.sleep(60)
        except Exception as exc:  # noqa: BLE001
            if not warned:
                log.warning("music: %s", exc)
                warned = True
            state.music = None
            await asyncio.sleep(30)
        await asyncio.sleep(base)
