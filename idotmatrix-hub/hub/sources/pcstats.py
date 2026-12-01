"""PC usage (CPU, RAM, GPU, network) and which apps are running."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import time

import psutil

from ..config import hex_to_rgb
from ..state import HubState

log = logging.getLogger("hub.pc")


def _nvidia() -> tuple[float, float] | None:
    """(utilization %, temperature C) of the first NVIDIA GPU, if any."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip().splitlines()
        util, temp = (float(x) for x in out[0].split(","))
        return util, temp
    except Exception:  # noqa: BLE001
        return None


def running_process_names() -> set[str]:
    names = set()
    for p in psutil.process_iter(["name"]):
        try:
            if p.info["name"]:
                names.add(p.info["name"].lower())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return names


async def run(state: HubState, cfg: dict) -> None:
    psutil.cpu_percent(None)  # prime
    last_net = psutil.net_io_counters()
    last_t = time.time()
    gpu_ok = cfg.get("gpu", True)
    tick = 0
    while True:
        await asyncio.sleep(2)
        tick += 1
        now = time.time()
        net = psutil.net_io_counters()
        dt = max(0.1, now - last_t)
        pc = {
            "cpu": psutil.cpu_percent(None),
            "ram": psutil.virtual_memory().percent,
            "net_down": (net.bytes_recv - last_net.bytes_recv) / dt,
            "net_up": (net.bytes_sent - last_net.bytes_sent) / dt,
            "gpu": state.pc.get("gpu"),
            "gpu_temp": state.pc.get("gpu_temp"),
        }
        last_net, last_t = net, now
        if gpu_ok and tick % 3 == 1:
            g = await asyncio.to_thread(_nvidia)
            if g is None:
                gpu_ok = False  # no NVIDIA GPU / driver - stop trying
                pc["gpu"] = pc["gpu_temp"] = None
            else:
                pc["gpu"], pc["gpu_temp"] = g
        state.pc = pc
        if tick % 3 == 1:  # app status every ~6 s
            names = await asyncio.to_thread(running_process_names)
            apps = []
            for a in cfg.get("apps", []):
                match = str(a.get("match") or a.get("label", "")).lower()
                apps.append({
                    "label": a.get("label", match),
                    "color": hex_to_rgb(a.get("color"), (200, 200, 200)),
                    "running": bool(match) and any(match in n for n in names),
                })
            state.apps = apps
