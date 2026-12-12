@echo off
rem Double-click to start BassLane (or just open it if it's already running).
rem Close this window to stop the server.
cd /d "%~dp0"
uv run python -m basslane
if errorlevel 1 pause
