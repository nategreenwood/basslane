"""Song processing: source -> mix.wav -> bass/backing stems -> notes -> beat grid -> tab -> chart.json."""
from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from pathlib import Path

import librosa
import numpy as np

from . import DATA_DIR
from .audio import MAX_DURATION_S, decode_to_wav, download
from .separate import separate_bass
from .tab import assign_tab, choose_tuning
from .transcribe import transcribe_bass

log = logging.getLogger("basslane")
_meta_lock = threading.Lock()
CHART_VERSION = 1


# ---------- metadata ----------

def song_dir(song_id: str) -> Path:
    return DATA_DIR / song_id


def read_meta(song_id: str) -> dict:
    return json.loads((song_dir(song_id) / "meta.json").read_text(encoding="utf-8"))


def write_meta(song_id: str, meta: dict) -> None:
    path = song_dir(song_id) / "meta.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    tmp.replace(path)


def update_meta(song_id: str, **changes) -> dict:
    with _meta_lock:
        meta = read_meta(song_id)
        meta.update(changes)
        meta["updated"] = time.time()
        write_meta(song_id, meta)
        return meta


# ---------- rhythm ----------

def beat_grid(mix_wav: Path) -> tuple[float, np.ndarray]:
    y, sr = librosa.load(str(mix_wav), sr=22050, mono=True)
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, hop_length=512, units="time")
    return float(np.atleast_1d(tempo)[0]), np.asarray(beats, dtype=float)


def downbeat_phase(beats: np.ndarray, notes: list[dict]) -> int:
    """Guess which of every 4 beats is beat 1, assuming 4/4: the bass tends to land on the one."""
    if len(beats) < 8 or not notes:
        return 0
    starts = np.array([n["t"] for n in notes])
    weights = np.array([n["d"] for n in notes])
    scores = []
    for phase in range(4):
        b = beats[phase::4]
        idx = np.searchsorted(starts, b)
        score = 0.0
        for bi, i in zip(b, idx):
            for j in (i - 1, i):
                if 0 <= j < len(starts) and abs(starts[j] - bi) < 0.07:
                    score += weights[j]
        scores.append(score)
    return int(np.argmax(scores))


def quantize(notes: list[dict], beats: np.ndarray, subdivisions: int = 4, max_shift: float = 0.035) -> None:
    """Gently snap note starts to the 16th-note grid when they're already close to it."""
    if len(beats) < 2:
        return
    grid = []
    for a, b in zip(beats[:-1], beats[1:]):
        grid.extend(a + (b - a) * k / subdivisions for k in range(subdivisions))
    grid.append(beats[-1])
    grid = np.array(grid)
    for n in notes:
        i = int(np.clip(np.searchsorted(grid, n["t"]), 1, len(grid) - 1))
        g = grid[i - 1] if abs(grid[i - 1] - n["t"]) < abs(grid[i] - n["t"]) else grid[i]
        spacing = grid[i] - grid[i - 1]
        if abs(g - n["t"]) <= min(max_shift, 0.3 * spacing):
            end = n["t"] + n["d"]
            n["t"] = round(float(g), 4)
            n["d"] = round(max(0.03, end - n["t"]), 4)


# ---------- main job ----------

def find_source(d: Path) -> Path | None:
    for p in d.glob("source.*"):
        if p.suffix not in (".part", ".ytdl", ".json"):
            return p
    return None


def process(song_id: str) -> None:
    d = song_dir(song_id)
    meta = read_meta(song_id)
    t0 = time.time()

    def stage(label: str, progress: float, **kw) -> None:
        update_meta(song_id, status="processing", stage=label, progress=round(progress, 3), **kw)

    try:
        src = find_source(d)
        if src is None:
            url = meta.get("sourceUrl")
            if not url:
                raise ValueError("No audio file or link for this song.")
            stage("Downloading audio", 0.01)
            src, info = download(url, d, lambda f: stage("Downloading audio", 0.01 + 0.12 * f))
            update_meta(
                song_id,
                title=info.get("title") or meta.get("title"),
                artist=info.get("artist") or info.get("uploader") or "",
                thumbnail=info.get("thumbnail") or "",
            )

        stage("Decoding audio", 0.14)
        mix = d / "mix.wav"
        decode_to_wav(src, mix)
        duration = float(librosa.get_duration(path=str(mix)))
        if duration > MAX_DURATION_S:
            raise ValueError(f"Audio is {duration / 60:.0f} min long; the limit is {MAX_DURATION_S // 60} min.")
        update_meta(song_id, duration=round(duration, 2))

        stage("Separating the bass (AI)", 0.16)
        device = separate_bass(
            mix, d / "bass.wav", d / "backing.wav",
            on_progress=lambda f: stage("Separating the bass (AI)", 0.16 + 0.5 * f),
        )

        stage("Transcribing bass notes", 0.68)
        notes, tuning_cents = transcribe_bass(d / "bass.wav")

        stage("Finding the beat", 0.86)
        tempo, beats = beat_grid(mix)
        quantize(notes, beats)
        phase = downbeat_phase(beats, notes)

        stage("Choosing strings and frets", 0.94)
        tuning = choose_tuning(notes)
        assign_tab(notes, tuning)

        meta = read_meta(song_id)
        chart = {
            "version": CHART_VERSION,
            "title": meta.get("title", ""),
            "artist": meta.get("artist", ""),
            "duration": round(duration, 3),
            "tempo": round(tempo, 2),
            "beats": [round(float(b), 4) for b in beats],
            "downbeatPhase": phase,
            "beatsPerBar": 4,
            "tuning": tuning,
            "tuningOffsetCents": tuning_cents,
            "notes": notes,
            "audio": {"mix": "mix.wav", "bass": "bass.wav", "backing": "backing.wav"},
        }
        (d / "chart_auto.json").write_text(json.dumps(chart), encoding="utf-8")
        (d / "chart.json").write_text(json.dumps(chart), encoding="utf-8")
        update_meta(
            song_id, status="done", stage="Ready", progress=1.0, error=None,
            noteCount=len(notes), tempo=round(tempo, 1), device=device,
            processingSeconds=round(time.time() - t0, 1), chartSource="audio",
        )
        if find_tab(d) is not None:  # reprocessing a song that has an imported tab: re-align it
            apply_tab(song_id, meta.get("tabTrack"))
        log.info("song %s done: %d notes in %.1fs on %s", song_id, len(notes), time.time() - t0, device)
    except Exception as exc:  # report every failure on the song card
        log.error("song %s failed:\n%s", song_id, traceback.format_exc())
        update_meta(song_id, status="error", stage="Failed", error=str(exc)[:600] or exc.__class__.__name__)


# ---------- imported tabs ----------

def find_tab(d: Path) -> Path | None:
    for p in d.glob("tab.*"):
        return p
    return None


def apply_tab(song_id: str, track_index: int | None = None) -> None:
    """Align the song's imported tab (tab.gp5 etc.) to its bass stem and make it the active chart.
    The audio-derived chart stays in chart_auto.json."""
    from .align import align_tab
    from .gptab import read_tab

    d = song_dir(song_id)
    t0 = time.time()
    try:
        tab_path = find_tab(d)
        if tab_path is None:
            raise ValueError("No tab file for this song.")
        if not (d / "bass.wav").exists():
            raise ValueError("Analyze the song before importing a tab.")
        update_meta(song_id, status="processing", stage="Reading the tab", progress=0.2)
        tab = read_tab(tab_path, track_index)
        update_meta(song_id, stage="Lining the tab up with the recording", progress=0.5)
        auto_path = d / "chart_auto.json"
        if not auto_path.exists():  # songs analysed before tab support
            auto_path.write_text((d / "chart.json").read_text(encoding="utf-8"), encoding="utf-8")
        auto = json.loads(auto_path.read_text(encoding="utf-8"))
        aligned = align_tab(tab, d / "bass.wav", auto["duration"])

        chart = dict(auto)
        chart.update({
            "tempo": aligned["tempo"],
            "beats": aligned["beats"],
            "beatBar": aligned["beatBar"],
            "beatNum": aligned["beatNum"],
            "bars": aligned["bars"],
            "downbeatPhase": 0,
            "tuning": aligned["tuning"],
            "notes": aligned["notes"],
            "source": "tab",
            "tabTrack": tab["track"]["name"],
            "alignment": aligned["stats"],
        })
        (d / "chart.json").write_text(json.dumps(chart), encoding="utf-8")
        stats = aligned["stats"]
        update_meta(
            song_id, status="done", stage="Ready", progress=1.0, error=None, tabError=None,
            chartSource="tab", tabTrack=tab["track"]["index"], tabTrackName=tab["track"]["name"],
            tabTracks=tab["track"]["tracks"], tabMatch=stats["snapped"], tabShift=stats["shift"],
            noteCount=len(aligned["notes"]), tempo=round(aligned["tempo"], 1),
        )
        log.info("song %s: tab aligned in %.1fs, %s", song_id, time.time() - t0, stats)
    except Exception as exc:
        log.error("song %s tab import failed:\n%s", song_id, traceback.format_exc())
        # the song itself is fine: fall back to the audio chart and report the tab problem
        auto_path = d / "chart_auto.json"
        if auto_path.exists():
            (d / "chart.json").write_text(auto_path.read_text(encoding="utf-8"), encoding="utf-8")
        update_meta(song_id, status="done", stage="Ready", progress=1.0, chartSource="audio",
                    tabError=str(exc)[:600] or exc.__class__.__name__)


def remove_tab(song_id: str) -> dict:
    d = song_dir(song_id)
    for p in d.glob("tab.*"):
        p.unlink()
    auto_path = d / "chart_auto.json"
    if auto_path.exists():
        auto = json.loads(auto_path.read_text(encoding="utf-8"))
        (d / "chart.json").write_text(json.dumps(auto), encoding="utf-8")
        return update_meta(song_id, chartSource="audio", tabError=None, tabTrackName=None, tabMatch=None,
                           tabShift=None, noteCount=len(auto["notes"]), tempo=round(auto["tempo"], 1))
    return update_meta(song_id, chartSource="audio", tabError=None)
