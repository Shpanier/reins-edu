@echo off
rem Start REINS Edu on Windows: double-click this file.
rem
rem The first start installs what REINS Edu needs into this folder (Python
rem included, through the tool "uv"); later starts take a few seconds. Then the
rem lecturer's dashboard opens in the browser.
rem
rem   start.bat --port 8020     another port (default 8010)
rem   start.bat --lan           also reachable from the local network
rem   start.bat --no-browser    don't open the browser
setlocal
cd /d "%~dp0"
rem Exercises are written in UTF-8 (Hebrew too); Windows defaults to an older encoding.
set PYTHONUTF8=1
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
rem Windows on ARM (Snapdragon laptops, Windows on a Mac in Parallels): several packages
rem REINS Edu uses have no ARM build for Windows, so it runs the x64 Python, which
rem Windows runs by emulation.
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "UV_PYTHON=cpython-3.12-windows-x86_64-none"
if /i "%PROCESSOR_ARCHITEW6432%"=="ARM64" set "UV_PYTHON=cpython-3.12-windows-x86_64-none"

where uv >nul 2>nul
if errorlevel 1 (
  echo ==^> Installing uv ^(it installs Python and the packages REINS Edu needs^)...
  powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
)
where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo uv was installed but this window doesn't see it yet. Close this window and double-click start.bat again.
  pause
  exit /b 1
)

if not exist .venv (
  echo ==^> First start: downloading the packages ^(about 350 MB, a few minutes^)...
)
rem The launcher runs the server, and runs it again after an update from the dashboard.
rem The rest is on the same line on purpose: Windows reads a .bat file line by line while
rem it runs, and an update may have replaced this file in the meantime.
uv run --frozen python -m backend.launcher %* || (echo. & echo REINS Edu stopped with an error ^(see above^). & pause) & endlocal & exit /b
