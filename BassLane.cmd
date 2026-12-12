@echo off
rem Double-click to start BassLane; it opens in your browser. Close this window to stop it.
cd /d "%~dp0"
uv run python -m basslane
pause
