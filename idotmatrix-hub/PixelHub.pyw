# Double-click to start Pixel Hub (no console window). Same as PixelHub.exe in the built app.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hub.desktop import main  # noqa: E402

main()
