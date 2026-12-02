"""Make sure only one Pixel Hub runs.

Two copies would fight over the frame's Bluetooth connection and the ports.
When the control-panel port is taken:
  * by another Pixel Hub (e.g. an older version still open) -> ask it to quit,
    and if it's an old version without that option, close it;
  * by some other program -> use the next free port instead.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import urllib.request

log = logging.getLogger("hub")


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # Same rules the web server itself uses: on macOS/Linux SO_REUSEADDR (so leftover
        # closed connections don't count as "busy"); on Windows a plain bind, which
        # fails only if another program is really listening there.
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _is_pixel_hub(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=2) as r:
            return "screens" in json.loads(r.read().decode())
    except Exception:  # noqa: BLE001
        return False


def _ask_to_quit(port: int) -> None:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:  # noqa: BLE001
        pass  # older versions don't have this


def _close_old_copy(port: int) -> bool:
    """Close the process listening on `port` - only if it's really Pixel Hub."""
    import psutil

    me = os.getpid()
    for c in psutil.net_connections(kind="tcp"):
        if c.status != psutil.CONN_LISTEN or not c.laddr or c.laddr.port != port or not c.pid or c.pid == me:
            continue
        try:
            p = psutil.Process(c.pid)
            cmd = " ".join(p.cmdline()).lower()
            if "python" in p.name().lower() and "-m hub" in cmd:
                log.info("closing the older Pixel Hub (process %s)", c.pid)
                p.terminate()
                p.wait(timeout=5)
                return True
        except Exception as exc:  # noqa: BLE001
            log.warning("could not close the other Pixel Hub: %s", exc)
    return False


async def claim_port(port: int) -> int:
    """Return a port we can use for the control panel."""
    if port_free(port):
        return port
    if await asyncio.to_thread(_is_pixel_hub, port):
        print("  Another Pixel Hub is already running - closing it so this one can take over...")
        await asyncio.to_thread(_ask_to_quit, port)
        for _ in range(10):
            await asyncio.sleep(0.5)
            if port_free(port):
                return port
        await asyncio.to_thread(_close_old_copy, port)
        for _ in range(10):
            await asyncio.sleep(0.5)
            if port_free(port):
                return port
        raise SystemExit("  Another Pixel Hub is still running. Close its window (or end Python in "
                         "Task Manager) and start again.")
    for alt in range(port + 1, port + 30):
        if port_free(alt):
            log.warning("port %d is used by another program - using %d instead", port, alt)
            return alt
    raise SystemExit(f"  No free port near {port}. Change 'Control panel port' in data/config.json.")
