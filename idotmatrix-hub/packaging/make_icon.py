"""Writes packaging/pixelhub.ico (the app + tray icon) from the same pixel art the app draws."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault("PIXELHUB_DATA", os.path.join(HERE, "_build_data"))

from hub.desktop import _tray_image  # noqa: E402

img = _tray_image().resize((256, 256), resample=0)
img.save(os.path.join(HERE, "pixelhub.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote pixelhub.ico")
