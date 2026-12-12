"""Audio acquisition and decoding: yt-dlp for links, a bundled ffmpeg for everything else."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable

import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
MAX_DURATION_S = 20 * 60
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def run_ffmpeg(*args: str) -> None:
    proc = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-v", "error", *args],
        capture_output=True,
        text=True,
        creationflags=_NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-400:]}")


def decode_to_wav(src: Path, dst: Path, sr: int = 44100, channels: int = 2) -> None:
    run_ffmpeg("-i", str(src), "-vn", "-ac", str(channels), "-ar", str(sr), "-c:a", "pcm_s16le", str(dst))


def download(url: str, out_dir: Path, on_progress: Callable[[float], None] | None = None) -> tuple[Path, dict]:
    """Download the best audio stream of a link. Returns (file path, info dict)."""
    from yt_dlp import YoutubeDL

    def hook(d: dict) -> None:
        if on_progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": FFMPEG,
        "progress_hooks": [hook],
        # YouTube needs a JavaScript runtime; allow Node as well as the default (Deno).
        "js_runtimes": {"deno": {}, "node": {}},
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("_type") == "playlist":
            raise ValueError("That link is a playlist; paste the link of a single video.")
        duration = info.get("duration") or 0
        if duration > MAX_DURATION_S:
            raise ValueError(f"Video is {duration // 60} min long; the limit is {MAX_DURATION_S // 60} min.")
        info = ydl.process_ie_result(info, download=True)
        downloads = info.get("requested_downloads") or []
        path = Path(downloads[0]["filepath"]) if downloads else Path(ydl.prepare_filename(info))
    return path, info
