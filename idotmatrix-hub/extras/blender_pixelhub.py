bl_info = {
    "name": "Pixel Hub render progress",
    "author": "Pixel Hub",
    "version": (2, 0, 0),
    "blender": (3, 0, 0),
    "location": "Runs automatically while rendering",
    "description": "Sends render progress (frames + samples) to the Pixel Hub LED frame app",
    "category": "Render",
}

# Install: Edit > Preferences > Add-ons > Install... > pick this file > tick it,
# then Save Preferences. Do this in EVERY Blender version your render queue
# (B-Renderon, Blender Render Queue...) uses - background jobs load your saved
# add-ons, so they report progress too. (Jobs started with --factory-startup
# skip add-ons; Pixel Hub still detects them, just without an exact %.)
#
# Pixel Hub must be running on the same computer (http://127.0.0.1:8766).

import json
import os
import re
import sys
import threading
import time
import urllib.request

import bpy
from bpy.app.handlers import persistent

HUB_URL = "http://127.0.0.1:8766/api/render"
SAMPLE_PATTERNS = [re.compile(r"Sample (\d+)/(\d+)"), re.compile(r"Rendering (\d+) / (\d+) samples"),
                   re.compile(r"Path Tracing Sample (\d+)/(\d+)")]
_job = {}


def _name():
    path = bpy.data.filepath
    return os.path.splitext(os.path.basename(path))[0] if path else "Blender"


def _post(payload, wait=False):
    def send():
        try:
            req = urllib.request.Request(HUB_URL, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5).read()
        except Exception:
            pass  # Pixel Hub not running - never disturb the render
    if wait:
        send()  # final message: send before Blender exits
    else:
        threading.Thread(target=send, daemon=True).start()


def _frames_from_argv(scene):
    """Total frames for background renders, from Blender's own command line."""
    argv = sys.argv
    if "-f" in argv or "--render-frame" in argv:
        i = argv.index("-f") if "-f" in argv else argv.index("--render-frame")
        try:
            total = 0
            for part in argv[i + 1].split(","):  # "5", "1,3,5" or "1..10"
                a, _, b = part.partition("..")
                total += (int(b) - int(a) + 1) if b else 1
            return max(1, total)
        except (IndexError, ValueError):
            return 1
    if "-a" in argv or "--render-anim" in argv:
        return max(1, (scene.frame_end - scene.frame_start) // max(1, scene.frame_step) + 1)
    return None


def _progress():
    total = _job["total"] or 1
    return min(1.0, (_job["done"] + _job["sample_frac"]) / total)


def _send_progress(force=False):
    now = time.time()
    if not force and now - _job.get("last_post", 0) < 2:
        return
    _job["last_post"] = now
    prog = _progress()
    elapsed = now - _job["start"]
    eta = elapsed / prog - elapsed if prog > 0.02 else None
    _post({"name": _job["name"], "progress": prog, "eta": eta, "status": "progress",
           "frame": _job["done"] + 1, "frames": _job["total"]})


@persistent
def on_init(scene, *_):
    total = _frames_from_argv(scene) if bpy.app.background else None
    _job.clear()
    _job.update(start=time.time(), name=_name(), done=0, started_frames=0, sample_frac=0.0,
                total=total or 1, known_total=total is not None,
                anim_total=max(1, (scene.frame_end - scene.frame_start) // max(1, scene.frame_step) + 1))
    _post({"name": _job["name"], "status": "start"})


@persistent
def on_pre(scene, *_):
    if not _job:
        return
    _job["started_frames"] += 1
    _job["sample_frac"] = 0.0
    if _job["started_frames"] == 2 and not _job["known_total"]:
        _job["total"] = _job["anim_total"]  # second frame started -> it's an animation


@persistent
def on_post(scene, *_):
    if not _job:
        return
    _job["done"] += 1
    _job["sample_frac"] = 0.0
    _send_progress(force=True)


@persistent
def on_stats(*args):
    if not _job:
        return
    text = next((a for a in args if isinstance(a, str)), "")
    for pat in SAMPLE_PATTERNS:
        m = pat.search(text)
        if m and int(m.group(2)) > 0:
            _job["sample_frac"] = min(0.999, int(m.group(1)) / int(m.group(2)))
            _send_progress()
            return


@persistent
def on_complete(scene, *_):
    if _job:
        _post({"name": _job["name"], "status": "done"}, wait=True)
        _job.clear()


@persistent
def on_cancel(scene, *_):
    if _job:
        _post({"name": _job["name"], "status": "cancel"}, wait=True)
        _job.clear()


def _handlers():
    h = bpy.app.handlers
    out = [(h.render_init, on_init), (h.render_pre, on_pre), (h.render_post, on_post),
           (h.render_complete, on_complete), (h.render_cancel, on_cancel)]
    if hasattr(h, "render_stats"):
        out.append((h.render_stats, on_stats))
    return out


def register():
    for lst, fn in _handlers():
        if fn not in lst:
            lst.append(fn)


def unregister():
    for lst, fn in _handlers():
        if fn in lst:
            lst.remove(fn)
