@echo off
rem Troubleshooting: runs Pixel Hub with a console window so you can see every message.
cd /d "%~dp0"
title Pixel Hub (console)
.venv\Scripts\python.exe -m hub
pause
