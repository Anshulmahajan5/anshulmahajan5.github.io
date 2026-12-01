"""Render status.

Two ways to know a render is running:
1. Exact progress pushed by a plugin/script (the included Blender add-on, or any
   tool that can call `POST /api/render` locally or `/render` on the phone port).
2. A heuristic: a known render app (Blender, KeyShot, After Effects...) using a
   lot of CPU. Progress is unknown, so the ring just spins and shows elapsed time.
"""

from __future__ import annotations

import asyncio
import logging
import time

import psutil

from ..state import Alert, HubState

log = logging.getLogger("hub.render")
API_FRESH_SECONDS = 180


def update_render(state: HubState, p: dict, source: str = "api") -> None:
    """Apply a progress update: name, progress (0-1 or 0-100), eta (s), status."""
    status = str(p.get("status") or p.get("state") or "progress").lower()
    name = str(p.get("name") or "Render")
    cur = state.render or {}
    if status in ("done", "finished", "complete", "cancel", "cancelled", "error"):
        if cur:
            word = "FINISHED" if status in ("done", "finished", "complete") else status.upper()
            state.push_alert(Alert("phone", "clapper", (255, 140, 20), "RENDER", f"{name} {word}"))
            log.info("render: %s %s", name, word.lower())
        state.render = None
        state.poke()
        return
    prog = p.get("progress")
    if prog not in (None, ""):
        prog = float(prog)
        prog = prog / 100 if prog > 1 else prog
    else:
        prog = None
    eta = p.get("eta")
    eta = float(eta) if eta not in (None, "") else None
    if prog and prog > 0.02 and eta is None and cur.get("started"):
        elapsed = time.time() - cur["started"]
        eta = elapsed / prog - elapsed
    state.render = {
        "name": name, "progress": prog, "eta": eta, "source": source,
        "started": cur.get("started") if cur.get("name") == name else time.time(),
        "updated": time.time(),
    }
    state.poke()


async def run(state: HubState, cfg: dict) -> None:
    """Process heuristic (only touches renders it started itself)."""
    if not cfg.get("watch_processes", True):
        return
    targets = [t.lower() for t in cfg.get("processes", []) if t]
    threshold = float(cfg.get("cpu_threshold", 60))
    cores = psutil.cpu_count() or 1
    procs: dict[int, psutil.Process] = {}
    hot = cool = 0
    while True:
        await asyncio.sleep(5)
        # drop stale API renders
        r = state.render
        if r and r.get("source") != "process" and time.time() - r.get("updated", 0) > API_FRESH_SECONDS:
            state.render = None
        busy, busy_name = 0.0, ""
        seen = set()
        for p in psutil.process_iter(["name"]):
            try:
                n = (p.info["name"] or "").lower()
                if not any(t in n for t in targets):
                    continue
                seen.add(p.pid)
                if p.pid not in procs:
                    procs[p.pid] = p
                    p.cpu_percent(None)  # prime
                    continue
                use = procs[p.pid].cpu_percent(None) / cores
                if use > busy:
                    busy, busy_name = use, p.info["name"]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        for pid in list(procs):
            if pid not in seen:
                del procs[pid]
        if busy >= threshold:
            hot, cool = hot + 1, 0
        else:
            cool, hot = cool + 1, 0
        api_active = state.render and state.render.get("source") != "process"
        if hot >= 3 and not api_active:
            cur = state.render or {}
            if cur.get("source") != "process":
                log.info("render: %s looks busy (%.0f%% CPU) - showing render screen", busy_name, busy)
            state.render = {"name": busy_name.split(".")[0], "progress": None, "eta": None,
                            "source": "process", "started": cur.get("started", time.time()),
                            "updated": time.time()}
        elif cool >= 3 and state.render and state.render.get("source") == "process":
            state.render = None
