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
# A song can have one imported tab: a Guitar Pro file (tab.gp5 ...) or a text tab (tab.txt, with where it
# came from in tab_link.json). Both charts are kept, chart_auto.json and chart_tab.json, and chart.json is
# a copy of whichever is active, so switching never re-runs anything.

TAB_EXTS_GP = (".gp3", ".gp4", ".gp5")


def find_tab(d: Path) -> Path | None:
    for p in d.glob("tab.*"):
        return p
    return None


def _auto_chart(d: Path) -> dict:
    auto_path = d / "chart_auto.json"
    if not auto_path.exists():  # songs analysed before tab support
        auto_path.write_text((d / "chart.json").read_text(encoding="utf-8"), encoding="utf-8")
    return json.loads(auto_path.read_text(encoding="utf-8"))


def _clear_tab_files(d: Path) -> None:
    for p in [*d.glob("tab.*"), d / "tab_link.json", d / "chart_tab.json"]:
        p.unlink(missing_ok=True)


def save_text_tab(song_id: str, text: str, source: dict | None = None) -> None:
    """Store a text tab (pasted, or fetched from a link) as the song's tab."""
    d = song_dir(song_id)
    _clear_tab_files(d)
    # one kind of line break: on Windows, writing "\r\n" in text mode would double every one of them
    (d / "tab.txt").write_text(text.replace("\r\n", "\n").replace("\r", "\n"), encoding="utf-8", newline="\n")
    (d / "tab_link.json").write_text(json.dumps({k: v for k, v in (source or {}).items() if k != "text"}),
                                     encoding="utf-8")


GP_TRIES = 4   # Guitar Pro versions to download and score when a song page lists several


def fetch_gp_link(song_id: str, url: str) -> None:
    """Worker job for a guitarprotabs.org link. A version link imports that file. A song link lists
    several versions; the site's download counts don't say which fits *this* recording (on Schism the
    most downloaded scored 50%, a less popular one 55%), so download the most popular few that have a
    bass track, line each up with the bass stem, and keep the one whose notes match the recording best."""
    from .align import align_tab_best
    from .compare import bass_chroma
    from .gptab import read_tab
    from .tablink import GP_EXTS, GP_SITE, TabLinkError, download_guitarprotabs, guitarprotabs_versions

    d = song_dir(song_id)
    try:
        update_meta(song_id, status="processing", stage="Reading the tab page", progress=0.05, tabError=None)
        info = guitarprotabs_versions(url)
        versions = info["versions"]
        usable = [v for v in versions if v["format"] in GP_EXTS and (v["bass"] or len(versions) == 1)]
        if not usable:
            kinds = ", ".join(sorted({v["format"] or "?" for v in versions}))
            raise TabLinkError(f"None of the versions on that page has a bass track in a format BassLane reads "
                               f"(.gp3, .gp4, .gp5); they are {kinds}.")
        usable.sort(key=lambda v: -v["downloads"])
        usable = usable[:GP_TRIES]
        auto = _auto_chart(d)
        chroma = bass_chroma(d / "bass.wav")   # computed once, every version is checked against it
        tried, best = [], None
        for i, v in enumerate(usable):
            label = f"version {i + 1} of {len(usable)}" if len(usable) > 1 else "the tab"
            update_meta(song_id, stage=f"Trying {label}: {v['name']}", progress=0.1 + 0.7 * i / len(usable))
            entry = {"name": v["name"], "url": v["url"], "downloads": v["downloads"], "format": v["format"]}
            try:
                if i:
                    time.sleep(1.0)   # one file at a time, gently
                data, ext = download_guitarprotabs(v["url"])
                trial = d / f"_trial{ext}"
                trial.write_bytes(data)
                try:
                    tab = read_tab(trial, None)
                    aligned = align_tab_best(tab, d / "bass.wav", auto["duration"], chroma)
                finally:
                    trial.unlink(missing_ok=True)
                entry["agree"] = aligned["stats"]["agreement"]
                entry["track"] = tab["track"]["name"]
                if best is None or entry["agree"] > best[0]["agree"]:
                    best = (entry, data, ext)
            except Exception as exc:   # one broken file shouldn't stop the others
                log.warning("song %s: GP version %s failed: %s", song_id, v["url"], exc)
                entry["error"] = str(exc)[:200]
            tried.append(entry)
        if best is None:
            raise TabLinkError("None of the versions could be read: " + "; ".join(t.get("error", "") for t in tried))
        entry, data, ext = best
        _clear_tab_files(d)
        (d / f"tab{ext}").write_bytes(data)
        (d / "tab_link.json").write_text(json.dumps({
            "site": GP_SITE, "url": entry["url"], "songUrl": url, "title": info["title"],
            "artist": info["artist"], "kind": entry["name"], "tried": tried,
        }), encoding="utf-8")
    except Exception as exc:
        log.error("song %s GP link failed:\n%s", song_id, traceback.format_exc())
        update_meta(song_id, status="done", stage="Ready", progress=1.0, tabError=str(exc)[:600])
        return
    apply_tab(song_id)


def fetch_tab_link(song_id: str, url: str) -> None:
    """Worker job: read the tab from a web page, then line it up like any imported tab."""
    from .tablink import fetch_tab, is_guitarprotabs

    if is_guitarprotabs(url):
        fetch_gp_link(song_id, url)
        return
    try:
        update_meta(song_id, status="processing", stage="Reading the tab page", progress=0.1)
        found = fetch_tab(url)
        save_text_tab(song_id, found["text"], {**found, "url": url})
    except Exception as exc:
        log.error("song %s tab link failed:\n%s", song_id, traceback.format_exc())
        update_meta(song_id, status="done", stage="Ready", progress=1.0, tabError=str(exc)[:600])
        return
    apply_tab(song_id)


def apply_tab(song_id: str, track_index: int | None = None) -> None:
    """Align the song's imported tab to its bass stem, save it as chart_tab.json and make it the active
    chart, and compare it with the audio-derived chart (chart_auto.json, kept as it is)."""
    from .align import align_sections, align_tab_best
    from .compare import audio_agreement, audio_confirms, compare_charts, summary

    d = song_dir(song_id)
    t0 = time.time()
    try:
        tab_path = find_tab(d)
        if tab_path is None:
            raise ValueError("No tab for this song.")
        if not (d / "bass.wav").exists():
            raise ValueError("Analyze the song before importing a tab.")
        update_meta(song_id, status="processing", stage="Reading the tab", progress=0.2)
        auto = _auto_chart(d)
        text_tab = tab_path.suffix.lower() == ".txt"
        if text_tab:
            from .asciitab import parse_text_tab

            link = json.loads((d / "tab_link.json").read_text(encoding="utf-8")) \
                if (d / "tab_link.json").exists() else {}
            tab = parse_text_tab(tab_path.read_text(encoding="utf-8"), link.get("tuning"), auto["tempo"],
                                 link.get("title", ""), link.get("artist", ""))
        else:
            from .gptab import read_tab

            # a file from a link (guitarprotabs.org) says where it came from; an uploaded file doesn't
            link = json.loads((d / "tab_link.json").read_text(encoding="utf-8")) \
                if (d / "tab_link.json").exists() else {}
            tab = read_tab(tab_path, track_index)
        update_meta(song_id, stage="Lining the tab up with the recording", progress=0.5)
        if text_tab:
            aligned = align_sections(tab, d / "bass.wav", auto["duration"])
        else:
            aligned = align_tab_best(tab, d / "bass.wav", auto["duration"])

        chart = dict(auto)
        chart.update({"tuning": aligned["tuning"], "notes": aligned["notes"], "source": "tab",
                      "alignment": aligned["stats"]})
        if text_tab:
            # text tabs have no rhythm: keep the beat grid found in the audio
            chart.update({"tabTrack": link.get("site") or "text tab"})
            for k in ("beatBar", "beatNum", "bars"):
                chart.pop(k, None)
        else:
            chart.update({"tempo": aligned["tempo"], "beats": aligned["beats"], "beatBar": aligned["beatBar"],
                          "beatNum": aligned["beatNum"], "bars": aligned["bars"], "downbeatPhase": 0,
                          "tabTrack": tab["track"]["name"]})
        (d / "chart_tab.json").write_text(json.dumps(chart), encoding="utf-8")
        (d / "chart.json").write_text(json.dumps(chart), encoding="utf-8")

        update_meta(song_id, stage="Comparing with the auto chart", progress=0.85)
        stats = aligned["stats"]
        heard = audio_confirms(chart["notes"], d / "bass.wav")
        if text_tab:
            label = " · ".join(x for x in (link.get("site"), " - ".join(
                y for y in (link.get("artist"), link.get("title")) if y), link.get("kind")) if x) or "Pasted tab"
        elif link.get("site"):
            label = " · ".join(x for x in (link["site"], " - ".join(
                y for y in (link.get("artist"), link.get("kind") or link.get("title")) if y),
                tab["track"]["name"]) if x)
        else:
            label = tab["track"]["name"] or "Guitar Pro file"
        update_meta(
            song_id, status="done", stage="Ready", progress=1.0, error=None, tabError=None,
            chartSource="tab", tabKind="text" if text_tab else "gp", tabLabel=label, tabUrl=link.get("url"),
            tabTrack=None if text_tab else tab["track"]["index"],
            tabTrackName=None if text_tab else tab["track"]["name"],
            tabTracks=None if text_tab else tab["track"]["tracks"],
            tabMatch=stats["snapped"], tabShift=stats["shift"], tabOffset=stats.get("timestampOffset"),
            tabVersions=link.get("tried"),
            noteCount=len(aligned["notes"]), tempo=round(chart["tempo"], 1),
            compare=summary(compare_charts(chart["notes"], auto["notes"], ref_heard=[bool(h) for h in heard])),
            agreeTab=round(sum(1 for h in heard if h) / max(1, sum(1 for h in heard if h is not None)), 3),
            agreeAuto=audio_agreement(auto["notes"], d / "bass.wav"),
        )
        log.info("song %s: tab aligned in %.1fs, %s", song_id, time.time() - t0, stats)
    except Exception as exc:
        log.error("song %s tab import failed:\n%s", song_id, traceback.format_exc())
        # the song itself is fine: fall back to the audio chart and report the tab problem
        auto_path = d / "chart_auto.json"
        restored: dict = {}
        if auto_path.exists():
            auto_text = auto_path.read_text(encoding="utf-8")
            (d / "chart.json").write_text(auto_text, encoding="utf-8")
            auto = json.loads(auto_text)
            # the card shows these, and they described the old tab chart
            restored = {"noteCount": len(auto["notes"]), "tempo": round(auto["tempo"], 1)}
        (d / "chart_tab.json").unlink(missing_ok=True)
        update_meta(song_id, status="done", stage="Ready", progress=1.0, chartSource="audio",
                    compare=None, agreeTab=None, agreeAuto=None, tabOffset=None, **restored,
                    tabError=str(exc)[:600] or exc.__class__.__name__)


def set_chart(song_id: str, source: str) -> dict:
    """Make the auto chart ("audio") or the imported tab ("tab") the active chart."""
    d = song_dir(song_id)
    path = d / ("chart_tab.json" if source == "tab" else "chart_auto.json")
    if source == "audio":
        _auto_chart(d)
    if not path.exists():
        raise ValueError("This song has no imported tab." if source == "tab" else "This song has no chart yet.")
    chart = json.loads(path.read_text(encoding="utf-8"))
    (d / "chart.json").write_text(json.dumps(chart), encoding="utf-8")
    return update_meta(song_id, chartSource=source, noteCount=len(chart["notes"]), tempo=round(chart["tempo"], 1))


def remove_tab(song_id: str) -> dict:
    d = song_dir(song_id)
    _clear_tab_files(d)
    cleared = dict(tabError=None, tabTrackName=None, tabMatch=None, tabShift=None, tabKind=None, tabLabel=None,
                   tabUrl=None, tabOffset=None, tabVersions=None, compare=None, agreeTab=None, agreeAuto=None)
    if (d / "chart_auto.json").exists() or (d / "chart.json").exists():
        update_meta(song_id, **cleared)
        return set_chart(song_id, "audio")
    return update_meta(song_id, chartSource="audio", **cleared)
