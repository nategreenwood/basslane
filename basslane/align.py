"""Warp a tab's nominal timeline onto the recording.

1. Pitch-class features of the separated bass (chroma) and of the tab rendered on the same frame
   grid, plus a "silence" channel on both, so rests line up with quiet parts.
2. Dynamic time warping finds the best monotone match; the tab may cover only part of the audio
   (an intro the tab skips, a fade-out). It's tried at a few transpositions to catch recordings
   tuned down (or up) relative to the tab.
3. Notes are snapped to detected plucks; the per-note corrections are interpolated so beats and
   bar lines between notes move with them.
"""
from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

from .transcribe import HOP as ONSET_HOP, SR as ONSET_SR, detect_onsets

SR = 22050
HOP = 2048                      # ~93 ms per alignment frame
FRAME_S = HOP / SR
MAX_FRAMES = 3600               # keeps the DTW matrix around 100 MB; longer songs are pooled
SNAP_S = 0.14
ONSET_LATENCY_S = 0.015         # detected onsets trail the pluck by ~5-25 ms
SHIFTS = (0, -1, 1, -2, 2)      # semitone offsets of the recording relative to the tab
TUNING_NAMES = {
    (28, 33, 38, 43): "Standard", (26, 33, 38, 43): "Drop D", (27, 32, 37, 42): "Half step down",
    (26, 31, 36, 41): "Whole step down", (25, 32, 37, 42): "Drop C#", (24, 31, 36, 41): "Drop C",
    (23, 28, 33, 38, 43): "5-string standard", (22, 27, 32, 37, 42): "5-string half step down",
}


def tuning_name(midi: list[int]) -> str:
    return TUNING_NAMES.get(tuple(midi), "Custom")


def _audio_features(bass_wav: Path, pool: int) -> tuple[np.ndarray, np.ndarray]:
    y, _ = librosa.load(str(bass_wav), sr=SR, mono=True)
    y = y / (np.max(np.abs(y)) + 1e-9)
    chroma = librosa.feature.chroma_cqt(
        y=y, sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("C1"), n_octaves=5, bins_per_octave=36, norm=2,
    )
    rms = librosa.feature.rms(y=y, frame_length=HOP * 2, hop_length=HOP)[0][: chroma.shape[1]]
    active = (librosa.amplitude_to_db(rms, ref=np.max) > -35).astype(float)
    return _pool(np.vstack([chroma * active, 1.0 - active]), pool), y


def _tab_features(notes: list[dict], n_frames: int, pool: int, shift: int) -> np.ndarray:
    feat = np.zeros((13, n_frames))
    for n in notes:
        a = int(n["t"] / FRAME_S)
        b = max(a + 1, int(np.ceil((n["t"] + n["d"]) / FRAME_S)))
        if a >= n_frames:
            continue
        b = min(b, n_frames)
        feat[(n["midi"] + shift) % 12, a:b] += np.linspace(1.0, 0.4, b - a)
    active = feat[:12].sum(0) > 0
    norms = np.linalg.norm(feat[:12], axis=0)
    feat[:12, active] /= norms[active]
    feat[12] = (~active).astype(float)
    return _pool(feat, pool)


def _pool(x: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return x
    n = x.shape[1] // k * k
    return x[:, :n].reshape(x.shape[0], -1, k).mean(axis=2) if n else x


def _dtw(tab_f: np.ndarray, audio_f: np.ndarray) -> tuple[float, np.ndarray]:
    # rests vs silence must cost nothing and notes vs silence a lot: cosine handles both because
    # each frame is either chroma-only or silence-only
    eps = 1e-6
    tab_f = tab_f + eps
    audio_f = audio_f + eps
    try:
        # tempo ratio limited to 1/2..2 so silent stretches can't collapse
        D, wp = librosa.sequence.dtw(
            X=tab_f, Y=audio_f, metric="cosine", subseq=True,
            step_sizes_sigma=np.array([[1, 1], [1, 2], [2, 1]]), weights_mul=np.array([1.0, 1.0, 1.0]),
        )
    except Exception:
        D, wp = librosa.sequence.dtw(X=tab_f, Y=audio_f, metric="cosine", subseq=True)
    wp = wp[::-1]
    wp = wp[(wp[:, 0] < tab_f.shape[1]) & (wp[:, 1] < audio_f.shape[1])]
    a, b = tab_f[:, wp[:, 0]], audio_f[:, wp[:, 1]]
    cos = (a * b).sum(0) / (np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0))
    return float(np.mean(1.0 - cos)), wp


def _time_map(wp: np.ndarray, frame_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Monotone (tab seconds -> audio seconds) points from a warping path."""
    tab_idx, audio_idx = wp[:, 0], wp[:, 1]
    xs = np.unique(tab_idx)
    ys = np.array([np.median(audio_idx[tab_idx == i]) for i in xs])
    ys = np.maximum.accumulate(ys)
    # light smoothing of the staircase the frame grid produces
    if len(ys) > 5:
        k = 5
        padded = np.pad(ys, (k // 2, k // 2), mode="edge")
        ys = np.maximum.accumulate(np.convolve(padded, np.ones(k) / k, mode="valid"))
    return (xs + 0.5) * frame_s, (ys + 0.5) * frame_s


def align_tab(tab: dict, bass_wav: Path, audio_duration: float) -> dict:
    """Returns the tab's notes, beats and bars placed on the recording, plus alignment stats."""
    tab_frames = int(np.ceil(tab["duration"] / FRAME_S)) + 1
    audio_frames = int(np.ceil(audio_duration / FRAME_S)) + 1
    pool = max(1, int(np.ceil(max(tab_frames, audio_frames) / MAX_FRAMES)))
    frame_s = FRAME_S * pool

    audio_f, y = _audio_features(bass_wav, pool)
    best = None
    for shift in SHIFTS:
        cost, wp = _dtw(_tab_features(tab["notes"], tab_frames, pool, shift), audio_f)
        if best is None or cost < best[0] * (0.97 if shift else 1.0):  # prefer no shift unless clearly better
            best = (cost, wp, shift)
        if shift == 0:
            base_cost = cost
    cost, wp, shift = best
    map_x, map_y = _time_map(wp, frame_s)

    def coarse(t):
        return np.interp(t, map_x, map_y)

    # snap note starts to plucks found in the bass stem (the detector reports them a little late)
    y_on = librosa.resample(y, orig_sr=SR, target_sr=ONSET_SR)
    onsets = detect_onsets(y_on) * ONSET_HOP / ONSET_SR - ONSET_LATENCY_S
    notes = [dict(n) for n in tab["notes"]]
    starts = sorted({n["t"] for n in notes})

    # Anchors are notes matched to a pluck: (tab time, audio time). Between anchors, time is
    # interpolated linearly (the tempo is steady over a few notes), which is much more precise
    # than the chroma warp inside runs of repeated pitches. Outside them the warp is used.
    anchor_x = anchor_y = np.array([])

    def place(t):
        t = np.asarray(t, dtype=float)
        if anchor_x.size < 2:
            return coarse(t) + (anchor_y[0] - coarse(anchor_x[0]) if anchor_x.size else 0.0)
        inside = np.interp(t, anchor_x, anchor_y)
        before = coarse(t) + (anchor_y[0] - coarse(anchor_x[0]))
        after = coarse(t) + (anchor_y[-1] - coarse(anchor_x[-1]))
        return np.where(t < anchor_x[0], before, np.where(t > anchor_x[-1], after, inside))

    snapped_at: dict[float, float] = {}
    for window in (SNAP_S, 0.09, 0.07):
        snapped_at = {}
        xs, ys = [], []
        prev = -1.0
        for st in starts:
            guess = float(place(st))
            if onsets.size:
                j = int(np.argmin(np.abs(onsets - guess)))
                cand = float(onsets[j])
                if abs(cand - guess) <= window and cand > prev + 0.03:
                    snapped_at[st] = cand
                    xs.append(st)
                    ys.append(cand)
                    prev = cand
                    continue
            prev = max(prev, guess)
        xs, ys = np.array(xs), np.array(ys)
        if xs.size >= 5:  # drop matches that disagree with their neighbours' timing
            r = ys - coarse(xs) if not anchor_x.size else ys - place(xs)
            local = np.array([np.median(r[max(0, i - 4): i + 5]) for i in range(len(r))])
            keep = np.abs(r - local) < 0.06
            for st in xs[~keep]:
                snapped_at.pop(st, None)
            xs, ys = xs[keep], ys[keep]
        if xs.size:
            anchor_x, anchor_y = xs, ys

    for n in notes:
        start = snapped_at.get(n["t"], float(place(n["t"])))
        end = float(place(n["t"] + n["d"]))
        n["t"] = round(start, 4)
        n["d"] = round(max(0.04, end - start), 4)
        n["midi"] = n["midi"] + shift  # sounding pitch on the recording
        n["conf"] = 1.0
    notes.sort(key=lambda n: (n["t"], n["string"]))
    for cur, nxt in zip(notes, notes[1:]):  # keep notes from running into the next pluck
        if nxt["t"] > cur["t"] and cur["t"] + cur["d"] > nxt["t"]:
            cur["d"] = round(max(0.04, nxt["t"] - cur["t"]), 4)

    beats = np.round(place(np.array(tab["beats"], dtype=float)), 4)
    bars = [dict(b, t=round(float(place(b["t"])), 4)) for b in tab["bars"]]
    intervals = np.diff(beats)
    tempo = float(60.0 / np.median(intervals)) if intervals.size and np.median(intervals) > 0 else tab["tempo"]

    tuning = dict(tab["tuning"])
    tuning["midi"] = [m + shift for m in tuning["midi"]]
    tuning["names"] = [librosa.midi_to_note(m, octave=False, unicode=False) for m in tuning["midi"]]
    tuning["name"] = tuning_name(tuning["midi"])

    distinct = len(starts)
    return {
        "notes": notes,
        "beats": beats.tolist(),
        "beatBar": tab["beatBar"],
        "beatNum": tab["beatNum"],
        "bars": bars,
        "tempo": round(tempo, 2),
        "tuning": tuning,
        "stats": {
            "snapped": round(len(snapped_at) / max(1, distinct), 3),
            "cost": round(cost, 4),
            "costNoShift": round(base_cost, 4),
            "shift": shift,
            "audioStart": round(float(coarse(tab["notes"][0]["t"])), 2),
        },
    }
