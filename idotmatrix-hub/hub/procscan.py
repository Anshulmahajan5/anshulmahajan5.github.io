"""One shared, low-cost look at running processes.

Feeds: app status dots, render-queue detection (background Blender jobs started
by B-Renderon, Blender Render Queue, the command line...), the "busy render
app" heuristic, and Pixel Hub's own CPU/RAM readout.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

import psutil

from .state import HubState

log = logging.getLogger("hub.procs")

PERF = {
    "eco": {"scan": 10, "stats": 5, "music": 5},
    "balanced": {"scan": 5, "stats": 2, "music": 3},
}


def perf(cfg: dict) -> dict:
    return PERF.get(cfg.get("system", {}).get("performance", "eco"), PERF["eco"])


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def parse_blender_cmdline(cmd: list[str]) -> dict | None:
    """Return job info if this Blender command line is a background render."""
    if not any(a in ("-b", "--background") for a in cmd):
        return None
    if not any(a in ("-a", "--render-anim", "-f", "--render-frame") for a in cmd):
        return None  # background, but not rendering (e.g. a script)
    blend = next((a for a in cmd if a.lower().endswith(".blend")), "")
    job = {"name": os.path.splitext(os.path.basename(blend))[0] or "Blender", "file": blend,
           "start": None, "end": None}
    for i, a in enumerate(cmd[:-1]):
        nxt = cmd[i + 1]
        if a in ("-s", "--frame-start"):
            job["start"] = _int(nxt)
        elif a in ("-e", "--frame-end"):
            job["end"] = _int(nxt)
        elif a in ("-f", "--render-frame"):
            frames = [_int(x) for x in nxt.replace("..", ",").split(",")]
            frames = [f for f in frames if f is not None]
            if frames:
                job["start"], job["end"] = min(frames), max(frames)
    return job


class ProcessScanner:
    def __init__(self, state: HubState, get_cfg) -> None:
        self.state = state
        self.get_cfg = get_cfg
        self.me = psutil.Process()
        self.me.cpu_percent(None)
        self.cores = psutil.cpu_count() or 1
        self.watch_cache: dict[int, psutil.Process] = {}
        self.hot = 0

    def scan(self, cfg: dict):
        """Runs in a worker thread. Returns (names, jobs, busy_job) or None."""
        want_apps = cfg["pc"].get("enabled") and cfg["pc"].get("apps")
        rcfg = cfg["render"]
        want_bg = rcfg.get("enabled") and rcfg.get("detect_blender_background", True)
        want_busy = rcfg.get("enabled") and rcfg.get("watch_processes", True)
        targets = [t.lower() for t in rcfg.get("processes", []) if t] if want_busy else []
        if not (want_apps or want_bg or targets):
            return None
        names: set[str] = set()
        jobs: dict[int, dict] = {}
        watched: dict[int, tuple[psutil.Process, str]] = {}
        for p in psutil.process_iter(["name"]):
            try:
                n = (p.info["name"] or "").lower()
                names.add(n)
                if want_bg and n.startswith("blender"):
                    job = parse_blender_cmdline(p.cmdline())  # only read for Blender processes
                    if job:
                        job["started"] = p.create_time()
                        jobs[p.pid] = job
                if targets and any(t in n for t in targets):
                    watched[p.pid] = (p, p.info["name"])
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        # busy render app heuristic (CPU of watched processes)
        busy_name, busy = "", 0.0
        for pid, (p, name) in watched.items():
            if pid not in self.watch_cache:
                self.watch_cache[pid] = p
                p.cpu_percent(None)  # prime; measured next scan
                continue
            try:
                use = self.watch_cache[pid].cpu_percent(None) / self.cores
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if use > busy:
                busy, busy_name = use, name
        for pid in list(self.watch_cache):
            if pid not in watched:
                del self.watch_cache[pid]
        self.hot = self.hot + 1 if busy >= float(rcfg.get("cpu_threshold", 60)) else 0
        busy_job = {"name": busy_name.split(".")[0], "busy": True} if self.hot >= 2 else None
        return names, jobs, busy_job

    async def run(self) -> None:
        while True:
            cfg = self.get_cfg()
            try:
                res = await asyncio.to_thread(self.scan, cfg)
                if res:  # apply on the event-loop thread
                    names, jobs, busy_job = res
                    self.state.proc_names = names
                    tracker = getattr(self.state, "render_tracker", None)
                    if tracker:
                        tracker.update_processes(jobs, busy_job, cfg)
                self.state.self_usage = {
                    "cpu": round(self.me.cpu_percent(None) / self.cores, 2),
                    "ram_mb": round(self.me.memory_info().rss / 1e6, 1),
                    "threads": self.me.num_threads(),
                    "updated": time.time(),
                }
            except Exception:  # noqa: BLE001
                log.exception("process scan failed")
            await asyncio.sleep(perf(cfg)["scan"])
