"""Put the Pixel Hub Blender add-on where Blender finds it (no manual download needed)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent / "extras" / "blender_pixelhub.py"
NAME = "blender_pixelhub.py"


def blender_config_root() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Blender Foundation" / "Blender"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Blender"
    return Path.home() / ".config" / "blender"


def installed_versions() -> list[Path]:
    """Blender versions that have been opened at least once (e.g. .../Blender/4.2)."""
    root = blender_config_root()
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        try:
            float(d.name)  # "3.6", "4.2" ...
        except ValueError:
            continue
        if d.is_dir():
            out.append(d)
    return out


def install() -> dict:
    """Copy the add-on into scripts/addons of every Blender version found."""
    if not ADDON.exists():
        return {"ok": False, "error": f"Add-on file is missing from Pixel Hub ({ADDON})."}
    versions = installed_versions()
    if not versions:
        return {"ok": False, "error": "No Blender settings folder found. Open Blender once, close it, then try again "
                                      "- or use 'Save the file' and install it by hand."}
    done, failed = [], []
    for v in versions:
        target = v / "scripts" / "addons"
        try:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ADDON, target / NAME)
            done.append(v.name)
        except OSError as exc:
            failed.append(f"{v.name} ({exc})")
    return {"ok": bool(done), "versions": done, "failed": failed,
            "error": "" if done else "Couldn't copy into Blender: " + "; ".join(failed)}


def save_copy() -> dict:
    """Copy the add-on to Downloads (or the home folder) and show it in the file manager."""
    if not ADDON.exists():
        return {"ok": False, "error": "Add-on file is missing from Pixel Hub."}
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        folder = Path.home()
    dest = folder / NAME
    shutil.copy2(ADDON, dest)
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(dest)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(dest)])
    except OSError:
        pass
    return {"ok": True, "path": str(dest)}
