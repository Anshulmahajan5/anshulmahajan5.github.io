"""Render status for the frame.

Three sources, merged into one "render" view:
1. Render-queue jobs: background Blender processes (`blender -b file.blend -a`)
   started by B-Renderon, Blender Render Queue, the command line, etc. Found
   from the process list - job name and frame range come from the command line.
2. Exact progress from the Pixel Hub Blender add-on (or any app/script that
   calls POST /api/render). Matched to a queue job by .blend file name.
3. Fallback: another render app (KeyShot, After Effects...) using lots of CPU.

When everything has finished (nothing running for 20 s - so the short gap
between two queue jobs doesn't count) one "RENDERS DONE" alert is shown.
"""

from __future__ import annotations

import logging
import time

from ..state import Alert, HubState

log = logging.getLogger("hub.render")
API_STALE = 300
DONE_DEBOUNCE = 20
ORANGE = (255, 140, 20)


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


class RenderTracker:
    def __init__(self, state: HubState) -> None:
        self.state = state
        state.render_tracker = self
        self.proc_jobs: dict[int, dict] = {}
        self.api: dict[str, dict] = {}
        self.busy: dict | None = None
        self.busy_started = 0.0
        self.seen: dict[str, bool] = {}
        self.empty_since: float | None = None
        self.notify_done = True
        self.enabled = True
        self.linked: set[str] = set()  # add-on jobs that belong to a queue process

    # ---- inputs ------------------------------------------------------------
    def api_update(self, p: dict, source: str = "addon") -> None:
        status = str(p.get("status") or p.get("state") or "progress").lower()
        name = str(p.get("name") or "Render")[:40]
        now = time.time()
        if status in ("done", "finished", "complete", "cancel", "cancelled", "error"):
            if name in self.api:
                log.info("render: %s %s", name, status)
            self.api.pop(name, None)
        else:
            prog = _num(p.get("progress"))
            if prog is not None and prog > 1:
                prog /= 100
            cur = self.api.get(name, {})
            self.api[name] = {
                "progress": prog if prog is not None else cur.get("progress"),
                "eta": _num(p.get("eta")),
                "frame": _num(p.get("frame")),
                "frames": _num(p.get("frames")),
                "started": cur.get("started", now),
                "updated": now,
                "source": source,
            }
        self.compose()

    def update_processes(self, jobs: dict[int, dict], busy: dict | None, cfg: dict) -> None:
        rc = cfg["render"]
        self.notify_done = rc.get("notify_done", True)
        self.enabled = rc.get("enabled", True)
        self.proc_jobs = jobs
        if busy and not self.busy:
            self.busy_started = time.time()
        self.busy = busy
        self.compose()

    # ---- merge -----------------------------------------------------------------
    def compose(self) -> None:
        now = time.time()
        self.api = {n: a for n, a in self.api.items() if now - a["updated"] < API_STALE}
        jobs, from_proc = [], {j["name"] for j in self.proc_jobs.values()}
        # a queue job whose Blender process is gone is finished/cancelled, even if
        # the add-on never got to say so
        for n in list(self.linked):
            if n not in from_proc:
                self.api.pop(n, None)
                self.linked.discard(n)
        self.linked |= {n for n in self.api if n in from_proc}
        for j in sorted(self.proc_jobs.values(), key=lambda j: j["started"]):
            a = self.api.get(j["name"], {})
            span = (j["end"] - j["start"] + 1) if j.get("start") is not None and j.get("end") is not None else None
            jobs.append({"name": j["name"], "started": j["started"], "source": "queue",
                         "progress": a.get("progress"), "eta": a.get("eta"),
                         "frame": a.get("frame"), "frames": a.get("frames") or span})
        for n, a in self.api.items():
            if n not in from_proc:
                jobs.append({"name": n, "started": a["started"], "source": a["source"],
                             "progress": a.get("progress"), "eta": a.get("eta"),
                             "frame": a.get("frame"), "frames": a.get("frames")})
        if not jobs and self.busy:
            jobs.append({"name": self.busy["name"], "started": self.busy_started, "source": "detected",
                         "progress": None, "eta": None, "frame": None, "frames": None})

        if jobs:
            for j in jobs:
                self.seen[j["name"]] = True
            self.empty_since = None
            main = next((j for j in jobs if j["progress"] is not None), jobs[0])
            main = dict(main)
            if main["progress"] and main["progress"] > 0.01 and not main["eta"]:
                elapsed = now - main["started"]
                main["eta"] = elapsed / main["progress"] - elapsed
            main["jobs"] = len(jobs)
            main["updated"] = now
            self.state.render = main
        else:
            self.state.render = None
            if self.seen:
                if self.empty_since is None:
                    self.empty_since = now
                elif now - self.empty_since >= DONE_DEBOUNCE:
                    names = list(self.seen)
                    self.seen.clear()
                    self.empty_since = None
                    msg = f"{names[0]} DONE" if len(names) == 1 else f"{len(names)} JOBS DONE"
                    log.info("render: all renders finished (%s)", ", ".join(names))
                    if self.notify_done and self.enabled:
                        self.state.push_alert(Alert("phone", "clapper", ORANGE, "RENDERS", msg))
        self.state.poke()


def update_render(state: HubState, p: dict, source: str = "api") -> None:
    """Entry point for the local API and the phone/network endpoint."""
    tracker = getattr(state, "render_tracker", None) or RenderTracker(state)
    tracker.api_update(p, "addon" if source == "api" else source)


async def run(state: HubState, cfg: dict) -> None:
    """Nothing to poll here - the shared process scanner feeds the tracker."""
    import asyncio

    getattr(state, "render_tracker", None) or RenderTracker(state)
    while True:
        await asyncio.sleep(3600)
