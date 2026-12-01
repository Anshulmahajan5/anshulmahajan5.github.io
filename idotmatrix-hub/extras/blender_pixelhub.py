bl_info = {
    "name": "Pixel Hub render progress",
    "author": "Pixel Hub",
    "version": (1, 0, 0),
    "blender": (3, 0, 0),
    "location": "Runs automatically while rendering",
    "description": "Sends render progress to the Pixel Hub LED frame app",
    "category": "Render",
}

# Install: Edit > Preferences > Add-ons > Install... > pick this file > enable it.
# The Pixel Hub app must be running on the same computer (it listens on
# http://127.0.0.1:8766). Change HUB_URL if you changed the control-panel port.

import json
import threading
import time
import urllib.request

import bpy
from bpy.app.handlers import persistent

HUB_URL = "http://127.0.0.1:8766/api/render"
_job = {"start": 0.0, "first": 0, "last": 0, "done": 0, "name": "Blender"}


def _post(payload):
    def send():
        try:
            req = urllib.request.Request(HUB_URL, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=2).read()
        except Exception:
            pass  # Pixel Hub not running - ignore
    threading.Thread(target=send, daemon=True).start()


@persistent
def on_init(scene, *_):
    _job.update(start=time.time(), first=scene.frame_start, last=scene.frame_end, done=0,
                name=(bpy.path.display_name_from_filepath(bpy.data.filepath) or "Blender")[:12])
    # progress unknown until the first frame finishes (stills never report a fraction)
    _post({"name": _job["name"], "status": "start"})


@persistent
def on_frame(scene, *_):
    _job["done"] += 1
    total = max(1, _job["last"] - _job["first"] + 1)
    frac = min(1.0, _job["done"] / total)
    elapsed = time.time() - _job["start"]
    eta = elapsed / frac - elapsed if frac > 0 else None
    _post({"name": _job["name"], "progress": frac, "eta": eta, "status": "progress"})


@persistent
def on_complete(scene, *_):
    _post({"name": _job["name"], "status": "done"})


@persistent
def on_cancel(scene, *_):
    _post({"name": _job["name"], "status": "cancel"})


HANDLERS = [
    (bpy.app.handlers.render_init, on_init),
    (bpy.app.handlers.render_post, on_frame),
    (bpy.app.handlers.render_complete, on_complete),
    (bpy.app.handlers.render_cancel, on_cancel),
]


def register():
    for lst, fn in HANDLERS:
        if fn not in lst:
            lst.append(fn)


def unregister():
    for lst, fn in HANDLERS:
        if fn in lst:
            lst.remove(fn)
