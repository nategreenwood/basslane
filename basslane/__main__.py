"""Run BassLane: `uv run python -m basslane` then open http://127.0.0.1:8790"""
import argparse
import logging
import threading
import webbrowser

import uvicorn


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
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    url = f"http://127.0.0.1:{args.port}"
    if _already_running(url):
        print(f"BassLane is already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # localhost only: the server downloads media and reads local files
    uvicorn.run("basslane.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
