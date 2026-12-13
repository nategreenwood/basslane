"""Run BassLane: `uv run python -m basslane` then open http://127.0.0.1:8790"""
import argparse
import logging
import shutil
import subprocess
import sys
import threading
import webbrowser

import uvicorn

from . import FRONTEND_DIR, WEB_DIR

# changes to these mean the built app is out of date
_FRONTEND_INPUTS = ["src", "public", "angular.json", "package.json", "package-lock.json",
                    "tsconfig.json", "tsconfig.app.json"]


def _newest_mtime(paths) -> float:
    newest = 0.0
    for p in paths:
        if p.is_dir():
            newest = max([newest, *(f.stat().st_mtime for f in p.rglob("*") if f.is_file())])
        elif p.exists():
            newest = max(newest, p.stat().st_mtime)
    return newest


def ensure_frontend(force: bool = False) -> None:
    """Build the Angular app (frontend/ -> frontend/dist) if it's missing or older than its source."""
    index = WEB_DIR / "index.html"
    stale = force or not index.exists() or \
        _newest_mtime(FRONTEND_DIR / p for p in _FRONTEND_INPUTS) > index.stat().st_mtime
    if not stale:
        return
    npm = shutil.which("npm")
    if npm is None:
        if index.exists():
            print("Note: the web app may be out of date, and npm (Node.js) wasn't found to rebuild it.")
            return
        sys.exit("BassLane's web app needs building, which needs Node.js: install it from https://nodejs.org "
                 "and run BassLane again.")
    if not (FRONTEND_DIR / "node_modules").exists():
        print("Installing the web app's packages (first run only)...")
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONTEND_DIR, check=True)
    print("Building the web app...")
    subprocess.run([npm, "run", "build"], cwd=FRONTEND_DIR, check=True)


def _already_running(url: str) -> bool:
    """True if a BassLane server already answers on this address."""
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"{url}/api/songs", timeout=2) as resp:
            return isinstance(json.load(resp), list)
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="basslane")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    parser.add_argument("--rebuild", action="store_true", help="rebuild the web app even if it looks current")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    url = f"http://127.0.0.1:{args.port}"
    if _already_running(url):
        print(f"BassLane is already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return
    ensure_frontend(force=args.rebuild)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # localhost only: the server downloads media and reads local files
    uvicorn.run("basslane.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
