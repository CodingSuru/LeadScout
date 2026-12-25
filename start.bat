@echo off
rem LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
rem Double-click to start. The first run installs what is needed into the .venv folder.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto packages

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython
echo Setting up LeadScout for the first time...
%PY% -m venv .venv || goto failed

:packages
fc /b requirements.txt ".venv\installed.txt" >nul 2>&1 && goto run
echo Installing packages. This needs the internet and can take a few minutes...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
copy /y requirements.txt ".venv\installed.txt" >nul

:run
if not defined LEADSCOUT_OPEN set "LEADSCOUT_OPEN=1"
echo Keep this window open while you use LeadScout. Close it to stop.
".venv\Scripts\python.exe" app.py || goto failed
exit /b 0

:nopython
echo Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/
echo During installation, tick "Add python.exe to PATH". Then double-click start.bat again.
pause
exit /b 1

:failed
echo.
echo LeadScout could not start. Read the message above.
pause
exit /b 1
