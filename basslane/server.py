"""Local web server: song library API, a single background worker, and the static web app."""
from __future__ import annotations

import logging
import queue
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles

from . import DATA_DIR, WEB_DIR
from . import pipeline

log = logging.getLogger("basslane")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".webm", ".mp4", ".mkv", ".mov",
              ".wma", ".aiff", ".aif"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov"}  # uploads the browser may be able to show as video
YOUTUBE_RE = re.compile(
    r"^https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})")

TAB_EXTS = {".gp3", ".gp4", ".gp5", ".gp", ".gpx"}

# a job is a song id (full analysis), ("tab", song id, track index or None) to line up an imported tab,
# or ("tablink", song id, url) to read a tab from a web page first
_jobs: "queue.Queue[str | tuple]" = queue.Queue()
_current: dict[str, str | None] = {"id": None}


def _worker() -> None:
    while True:
        job = _jobs.get()
        song_id = job if isinstance(job, str) else job[1]
        _current["id"] = song_id
        try:
            if pipeline.song_dir(song_id).exists():
                if isinstance(job, str):
                    pipeline.process(song_id)
                elif job[0] == "tablink":
                    pipeline.fetch_tab_link(song_id, job[2])
                else:
                    pipeline.apply_tab(song_id, job[2])
        finally:
            _current["id"] = None
            _jobs.task_done()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_worker, name="basslane-worker", daemon=True).start()
    # resume anything a previous run left half-done
    for meta in _all_meta():
        if meta.get("status") in ("queued", "processing"):
            pipeline.update_meta(meta["id"], status="queued", stage="Queued", progress=0)
            _jobs.put(meta["id"])
    yield


app = FastAPI(title="BassLane", lifespan=lifespan)


@app.middleware("http")
async def revalidate_app_files(request, call_next):
    """Make browsers re-check the page and scripts each load so an updated app is never stale.
    Song audio under /media keeps normal caching."""
    response = await call_next(request)
    if not request.url.path.startswith("/media/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _check_id(song_id: str) -> Path:
    if not ID_RE.match(song_id):
        raise HTTPException(400, "bad song id")
    d = pipeline.song_dir(song_id)
    if not (d / "meta.json").exists():
        raise HTTPException(404, "song not found")
    return d


def _all_meta() -> list[dict]:
    out = []
    if DATA_DIR.exists():
        for d in DATA_DIR.iterdir():
            if (d / "meta.json").exists():
                try:
                    out.append(pipeline.read_meta(d.name))
                except (OSError, ValueError):
                    continue
    return sorted(out, key=lambda m: m.get("created", 0), reverse=True)


def video_source(meta: dict) -> dict | None:
    """What the practice page can show as the song's picture: the YouTube video it came from
    (played in YouTube's own embedded player) or an uploaded video file."""
    m = YOUTUBE_RE.match(meta.get("sourceUrl") or "")
    if m:
        return {"kind": "youtube", "id": m.group(1)}
    if not meta.get("sourceUrl"):
        src = pipeline.find_source(pipeline.song_dir(meta["id"]))
        if src is not None and src.suffix.lower() in VIDEO_EXTS:
            return {"kind": "file", "url": f"/media/{meta['id']}/{src.name}"}
    return None


def _public(meta: dict) -> dict:
    d = pipeline.song_dir(meta["id"])
    return {**meta, "video": video_source(meta), "hasTab": (d / "chart_tab.json").exists()}


@app.get("/api/songs")
def list_songs() -> list[dict]:
    return [_public(m) for m in _all_meta()]


@app.get("/api/songs/{song_id}")
def get_song(song_id: str) -> dict:
    _check_id(song_id)
    return _public(pipeline.read_meta(song_id))


def _check_gp_ext(filename: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in TAB_EXTS:
        raise HTTPException(400, "Choose a Guitar Pro file (.gp5, .gp4 or .gp3).")
    if ext in (".gp", ".gpx"):
        raise HTTPException(400, f"{ext} files (Guitar Pro 6-8) aren't supported yet. Open the tab in "
                                 "Guitar Pro, TuxGuitar or Songsterr and export it as .gp5.")
    return ext


@app.post("/api/songs")
async def add_song(url: str | None = Form(None), file: UploadFile | None = File(None),
                   tab: UploadFile | None = File(None)) -> dict:
    """A song from a link or an audio/video file, optionally with a Guitar Pro tab: the tab is lined
    up with the recording as soon as the song has been analysed (process() imports any tab.* it finds)."""
    url = (url or "").strip()
    if not url and (file is None or not file.filename):
        raise HTTPException(400, "Paste a link or choose an audio file.")
    if url and not re.match(r"^https?://", url, re.I):
        raise HTTPException(400, "The link must start with http:// or https://")
    tab_ext, tab_data = None, b""
    if tab is not None and tab.filename:
        tab_ext = _check_gp_ext(tab.filename)
        tab_data = await tab.read()
        if len(tab_data) > 20 * 1024 * 1024:
            raise HTTPException(400, "That tab file is too big to be a tab.")

    song_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    d = pipeline.song_dir(song_id)
    d.mkdir(parents=True)
    title = url
    if file is not None and file.filename and not url:
        ext = Path(file.filename).suffix.lower()
        if ext not in AUDIO_EXTS:
            shutil.rmtree(d, ignore_errors=True)
            raise HTTPException(400, f"Unsupported file type {ext or '(none)'}.")
        with open(d / f"source{ext}", "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        title = Path(file.filename).stem
    if tab_ext:
        (d / f"tab{tab_ext}").write_bytes(tab_data)

    pipeline.write_meta(song_id, {
        "id": song_id, "title": title, "artist": "", "sourceUrl": url or None,
        "status": "queued", "stage": "Queued", "progress": 0, "error": None,
        "created": time.time(), "updated": time.time(),
        **({"tabFileName": tab.filename} if tab_ext else {}),
    })
    _jobs.put(song_id)
    return pipeline.read_meta(song_id)


@app.post("/api/songs/{song_id}/retry")
def retry_song(song_id: str) -> dict:
    _check_id(song_id)
    if _current["id"] == song_id:
        raise HTTPException(409, "This song is being processed right now.")
    meta = pipeline.update_meta(song_id, status="queued", stage="Queued", progress=0, error=None)
    _jobs.put(song_id)
    return meta


@app.post("/api/songs/{song_id}/tab")
async def import_tab(song_id: str, file: UploadFile = File(...), track: int | None = Form(None)) -> dict:
    d = _check_id(song_id)
    meta = pipeline.read_meta(song_id)
    if meta.get("status") != "done" or _current["id"] == song_id:
        raise HTTPException(409, "Wait until the song has finished analysing, then import the tab.")
    ext = _check_gp_ext(file.filename)
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "That file is too big to be a tab.")
    pipeline._clear_tab_files(d)
    (d / f"tab{ext}").write_bytes(data)
    out = pipeline.update_meta(song_id, status="queued", stage="Queued: lining up the tab", progress=0,
                               tabError=None, tabFileName=file.filename, tabTrack=track)
    _jobs.put(("tab", song_id, track))
    return out


def _check_ready(song_id: str) -> None:
    meta = pipeline.read_meta(song_id)
    if meta.get("status") != "done" or _current["id"] == song_id:
        raise HTTPException(409, "Wait until the song has finished analysing, then add the tab.")


@app.post("/api/songs/{song_id}/tab/text")
async def import_text_tab(song_id: str, url: str | None = Form(None), text: str | None = Form(None)) -> dict:
    """A text tab from a public web page (read in the background) or pasted in."""
    _check_id(song_id)
    _check_ready(song_id)
    url, text = (url or "").strip(), (text or "").strip()
    if text:
        if len(text) > 400_000:
            raise HTTPException(400, "That's too much text to be a tab.")
        pipeline.save_text_tab(song_id, text, {"site": "Pasted tab"})
        out = pipeline.update_meta(song_id, status="queued", stage="Queued: lining up the tab", progress=0,
                                   tabError=None)
        _jobs.put(("tab", song_id, None))
        return out
    if not re.match(r"^https?://", url, re.I):
        raise HTTPException(400, "Paste a link to a tab page (http:// or https://), or the tab itself.")
    out = pipeline.update_meta(song_id, status="queued", stage="Queued: reading the tab page", progress=0,
                               tabError=None)
    _jobs.put(("tablink", song_id, url))
    return out


@app.post("/api/songs/{song_id}/chart")
def choose_chart(song_id: str, source: str = Form(...)) -> dict:
    """Make the auto chart (source=audio) or the imported tab (source=tab) the one practice opens."""
    _check_id(song_id)
    if source not in ("audio", "tab"):
        raise HTTPException(400, "source must be audio or tab")
    if _current["id"] == song_id:
        raise HTTPException(409, "This song is being processed right now.")
    try:
        return _public(pipeline.set_chart(song_id, source))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/songs/{song_id}/tab/remove")
def remove_tab(song_id: str) -> dict:
    _check_id(song_id)
    if _current["id"] == song_id:
        raise HTTPException(409, "This song is being processed right now.")
    return pipeline.remove_tab(song_id)


@app.delete("/api/songs/{song_id}")
def delete_song(song_id: str) -> dict:
    d = _check_id(song_id)
    if _current["id"] == song_id:
        raise HTTPException(409, "Wait until this song finishes processing, then delete it.")
    shutil.rmtree(d)
    return {"deleted": song_id}


# Song audio and charts: /media/<id>/chart.json, /media/<id>/bass.wav ...
DATA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=DATA_DIR), name="media")
# the built Angular app (python -m basslane builds it first when needed)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True, check_dir=False), name="web")
