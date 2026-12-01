@echo off
cd /d "%~dp0"
title Pixel Hub
set PY=python
where py >nul 2>nul && set PY=py -3
if not exist .venv (
  echo First run: setting up Pixel Hub, this takes a minute...
  %PY% -m venv .venv || goto nopython
)
call .venv\Scripts\activate.bat
python -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
python -m hub
pause
exit /b 0
:nopython
echo.
echo Python 3.10 or newer is needed: https://www.python.org/downloads/
echo While installing, tick "Add python.exe to PATH", then run this file again.
pause
exit /b 1
:failed
echo.
echo Installing the required packages failed - see the messages above.
pause
exit /b 1
