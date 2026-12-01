"""PC usage (CPU, RAM, GPU, network) and which apps are running.

Built to be light: one psutil call per metric, GPU read through NVIDIA's
driver library (no programs launched), and app status taken from the shared
process scan instead of scanning again.
"""

from __future__ import annotations

import asyncio
import logging
import time

import psutil

from ..config import hex_to_rgb
from ..procscan import PERF
from ..state import HubState

log = logging.getLogger("hub.pc")


class _Gpu:
    """NVIDIA GPU via NVML (nvidia-ml-py). Silently unavailable otherwise."""

    def __init__(self) -> None:
        self.handle = None
        try:
            import pynvml

            pynvml.nvmlInit()
            self.nv = pynvml
            self.handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            log.info("pc: GPU %s", pynvml.nvmlDeviceGetName(self.handle))
        except Exception:  # noqa: BLE001 - no NVIDIA GPU / driver / package
            self.handle = None

    def read(self) -> tuple[float | None, float | None]:
        if not self.handle:
            return None, None
        try:
            util = self.nv.nvmlDeviceGetUtilizationRates(self.handle).gpu
            temp = self.nv.nvmlDeviceGetTemperature(self.handle, self.nv.NVML_TEMPERATURE_GPU)
            return float(util), float(temp)
        except Exception:  # noqa: BLE001
            return None, None


async def run(state: HubState, cfg: dict) -> None:
    interval = PERF.get(cfg.get("_perf", "eco"), PERF["eco"])["stats"]
    gpu = _Gpu() if cfg.get("gpu", True) else None
    psutil.cpu_percent(None)  # prime
    last_net, last_t = psutil.net_io_counters(), time.time()
    while True:
        await asyncio.sleep(interval)
        now = time.time()
        net = psutil.net_io_counters()
        dt = max(0.1, now - last_t)
        g_util, g_temp = gpu.read() if gpu else (None, None)
        state.pc = {
            "cpu": psutil.cpu_percent(None),
            "ram": psutil.virtual_memory().percent,
            "net_down": max(0.0, (net.bytes_recv - last_net.bytes_recv) / dt),
            "net_up": max(0.0, (net.bytes_sent - last_net.bytes_sent) / dt),
            "gpu": g_util,
            "gpu_temp": g_temp,
        }
        last_net, last_t = net, now
        names = getattr(state, "proc_names", set())
        apps = []
        for a in cfg.get("apps", []):
            match = str(a.get("match") or a.get("label", "")).lower().strip()
            if not match:
                continue
            apps.append({"label": a.get("label") or match,
                         "color": hex_to_rgb(a.get("color"), (200, 200, 200)),
                         "running": any(match in n for n in names)})
        state.apps = apps
