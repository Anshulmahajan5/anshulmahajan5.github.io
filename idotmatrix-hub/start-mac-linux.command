#!/bin/bash
# Double-click on macOS (or run ./start-mac-linux.command on Linux).
cd "$(dirname "$0")" || exit 1
if [ ! -d .venv ]; then
  echo "First run: setting up Pixel Hub, this takes a minute..."
  python3 -m venv .venv || { echo "Python 3.10+ is needed: https://www.python.org/downloads/"; read -r; exit 1; }
fi
source .venv/bin/activate
python -m pip install -q --disable-pip-version-check -r requirements.txt || { echo "Install failed - see above."; read -r; exit 1; }
python -m hub
