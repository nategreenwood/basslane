"""Monophonic bass transcription: pYIN pitch tracking + onset detection -> note events."""
from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

SR = 11025          # bass fundamentals sit below ~400 Hz, so a low rate is plenty and 4x faster
HOP = 128           # ~11.6 ms per frame
FRAME = 1024        # ~93 ms window: enough for two periods of a low B (31 Hz)
MIN_NOTE_S = 0.07
ATTACK_S = 0.09     # pitch can lock in before the pluck is detected; treat that window as one attack
BLIP_FRAMES = 3     # pitch runs shorter than this are smoothed into their neighbours
MIDI_RANGE = (23, 72)
ONSET_FFT = 1024


def _runs(labels: np.ndarray) -> list[list[int]]:
    """Run-length encode -> [[label, start, end_exclusive], ...]."""
    runs: list[list[int]] = []
    start = 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            runs.append([int(labels[start]), start, i])
            start = i
    return runs


def _merge_equal(runs: list[list[int]]) -> list[list[int]]:
    merged: list[list[int]] = []
    for r in runs:
        if merged and merged[-1][0] == r[0]:
            merged[-1][2] = r[2]
        else:
            merged.append(list(r))
    return merged


def _smooth_blips(runs: list[list[int]]) -> list[list[int]]:
    """Relabel very short runs with their longer neighbour's label. Every pass that finds a short
    run merges it into a neighbour, so the run count strictly falls and the loop ends."""
    runs = [list(r) for r in runs]
    while len(runs) > 1:
        lengths = [e - s for _, s, e in runs]
        short = [i for i, ln in enumerate(lengths) if ln < BLIP_FRAMES]
        if not short:
            break
        new_labels = [r[0] for r in runs]
        for i in short:
            nbrs = [j for j in (i - 1, i + 1) if 0 <= j < len(runs)]
            new_labels[i] = runs[max(nbrs, key=lambda j: lengths[j])][0]
        for r, lab in zip(runs, new_labels):
            r[0] = lab
        before = len(runs)
        runs = _merge_equal(runs)
        if len(runs) == before:  # two short neighbours swapped labels; settle it
            i = short[0]
            j = i + 1 if i + 1 < len(runs) else i - 1
            runs[i][0] = runs[j][0]
            runs = _merge_equal(runs)
    return runs


def detect_onsets(y: np.ndarray) -> np.ndarray:
    """Pluck frames (at SR/HOP) in a normalised mono bass signal sampled at SR."""
    # n_fft matches the pitch window (~93 ms); librosa's default (2048, ~186 ms at this rate) is longer
    # than a 16th note at 100 BPM, which blurs fast repeated plucks into one and makes onsets late
    onset_env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP, n_fft=ONSET_FFT, fmax=2000, n_mels=48)
    onset_frames = librosa.onset.onset_detect(onset_envelope=onset_env, sr=SR, hop_length=HOP, units="frames")
    if not onset_frames.size:
        return onset_frames
    # A note ending into near-silence also trips the log-spectral onset detector; a real pluck
    # makes the level rise. Keep onsets where the level dipped in the ~90 ms before and peaks just
    # after. (Comparing two fixed frames instead missed plucks reported a frame or two after the rise.)
    fine_db = librosa.amplitude_to_db(librosa.feature.rms(y=y, frame_length=256, hop_length=HOP)[0], ref=np.max)
    peak = np.array([fine_db[f:f + 4].max() for f in onset_frames])
    dip = np.array([fine_db[max(0, f - 8):f + 1].min() for f in onset_frames])
    return onset_frames[(peak - dip > 1.5) & (peak > -45)]


def pitch_track(y: np.ndarray) -> dict:
    """The slow part: pYIN pitch, level and plucks for a mono bass signal at SR, tuning-corrected."""
    y = y / (np.max(np.abs(y)) + 1e-9)
    f0, _voiced, vprob = librosa.pyin(
        y, fmin=29.0, fmax=420.0, sr=SR, frame_length=FRAME, hop_length=HOP, resolution=0.1,
    )
    rms = librosa.feature.rms(y=y, frame_length=FRAME, hop_length=HOP)[0]
    n = min(len(f0), len(rms))
    f0, vprob, rms = f0[:n], vprob[:n], rms[:n]
    db = librosa.amplitude_to_db(rms, ref=np.max)

    onset_frames = detect_onsets(y)
    onset_frames = onset_frames[onset_frames < n]

    midi = librosa.hz_to_midi(np.where(np.isfinite(f0), f0, 1.0))
    # pYIN's own voiced/unvoiced decision (f0 is NaN when unvoiced) is reliable on a separated stem;
    # its per-frame voicing probability is often low even on clean, loud notes, so don't gate on it.
    active = np.isfinite(f0) & (db > -40)

    # songs are often a little sharp or flat (old tape, detuned bands): centre the pitch grid on them
    offset = 0.0
    if active.sum() > 50:
        frac = midi[active] - np.round(midi[active])
        offset = float(np.angle(np.mean(np.exp(2j * np.pi * frac))) / (2 * np.pi))
        if abs(offset) < 0.1:
            offset = 0.0
        midi = midi - offset
    return {"n": n, "midi": midi, "active": active, "vprob": vprob, "db": db, "onsets": onset_frames,
            "tuning_cents": round(offset * 100)}


def transcribe_bass(path: Path) -> tuple[list[dict], int]:
    """Return (notes, tuning offset in cents). Each note: {t, d, midi, conf}."""
    y, _ = librosa.load(str(path), sr=SR, mono=True)
    if y.size == 0 or not np.any(y):
        return [], 0
    track = pitch_track(y)
    return notes_from_track(track), track["tuning_cents"]


def notes_from_track(track: dict) -> list[dict]:
    """The fast part: pitch track -> note events."""
    n, midi, active, vprob = track["n"], track["midi"], track["active"], track["vprob"]
    onset_frames = track["onsets"]
    labels = np.full(n, -1, dtype=int)
    labels[active] = np.round(midi[active]).astype(int)

    runs = _smooth_blips(_runs(labels))
    runs = _fix_octave_jumps(runs, onset_frames)

    min_frames = int(round(MIN_NOTE_S * SR / HOP))
    attack_frames = int(round(ATTACK_S * SR / HOP))
    frame_t = HOP / SR
    lookback = FRAME // HOP  # pitch changes register up to ~one window after the pluck
    notes: list[dict] = []
    last_start = -10**9
    for lab, s, e in runs:
        if lab < 0:
            continue
        # an onset just before or inside the start of a run is that note's own pluck: start there
        lo = max(s - lookback, last_start + min_frames)
        att = onset_frames[(onset_frames >= lo) & (onset_frames <= s + lookback) & (onset_frames < e - min_frames)]
        first = int(att[np.argmin(np.abs(att - s))]) if att.size else s
        bounds = [first]
        # later onsets inside the run are re-attacks (repeated notes on the same pitch)
        for f in onset_frames[(onset_frames > first) & (onset_frames >= s + attack_frames) & (onset_frames <= e - min_frames)]:
            if f - bounds[-1] >= min_frames:
                bounds.append(int(f))
        bounds.append(e)
        for start, b in zip(bounds[:-1], bounds[1:]):
            if b - max(start, s) < min_frames:
                continue
            seg = slice(max(start, s), b)
            pitch = int(np.round(np.median(midi[seg][active[seg]]))) if active[seg].any() else lab
            if not (MIDI_RANGE[0] <= pitch <= MIDI_RANGE[1]):
                continue
            voiced = midi[seg][active[seg]]
            last_start = start
            notes.append({
                "t": round(start * frame_t, 4),
                "d": round((b - start) * frame_t, 4),
                "midi": pitch,
                "conf": round(float(np.mean(vprob[seg])), 3),
                "_plucked": start != s or bool(att.size),
                # share of frames sitting on the note's pitch: a real note holds it, a glide doesn't
                "_steady": float(np.mean(np.abs(voiced - pitch) < STEADY_SEMITONES)) if voiced.size else 0.0,
                "_f0": start,
            })

    notes = _merge_attack_glides(notes)
    notes = _start_slides_early(notes, midi, active, min_frames)
    for nt in notes:
        for k in ("_plucked", "_steady", "_f0"):
            nt.pop(k, None)

    # never let a note overlap the next one
    for cur, nxt in zip(notes, notes[1:]):
        if cur["t"] + cur["d"] > nxt["t"]:
            cur["d"] = round(max(0.03, nxt["t"] - cur["t"]), 4)
    return notes


GLIDE_MAX_S = 0.11
STEADY_SEMITONES = 0.3
STEADY_SHARE = 0.7      # a short note this steady is a real note (a fast run), not the pitch settling
SLIDE_MAX_S = 0.15      # how far back a slide into a note may start


def _merge_attack_glides(notes: list[dict]) -> list[dict]:
    """A very short note running straight into the next one with no pluck between them is the
    pitch settling at the start of that next note (or a slide into it): fold it in."""
    out: list[dict] = []
    i = 0
    while i < len(notes):
        a = notes[i]
        if i + 1 < len(notes):
            b = notes[i + 1]
            gap = b["t"] - (a["t"] + a["d"])
            if (a["d"] < GLIDE_MAX_S and gap < 0.025 and not b["_plucked"] and abs(b["midi"] - a["midi"]) <= 7
                    and a["_steady"] < STEADY_SHARE):
                merged = dict(b)
                merged["d"] = round(b["t"] + b["d"] - a["t"], 4)
                merged["t"] = a["t"]
                merged["_plucked"] = a["_plucked"]
                notes[i + 1] = merged
                i += 1
                continue
        out.append(a)
        i += 1
    return out


def _start_slides_early(notes: list[dict], midi: np.ndarray, active: np.ndarray, min_frames: int) -> list[dict]:
    """A slide (or a quick hammer-on) moves the pitch smoothly from the last note to the next, and the
    in-between frames are too short to be notes, so the new note would only start once the pitch lands.
    For a note that wasn't plucked, start it where the pitch began heading for it instead (the walk
    back stops at any unvoiced frame, so a real gap between the notes is left alone)."""
    frame_t = HOP / SR
    max_back = int(round(SLIDE_MAX_S / frame_t))
    for a, b in zip(notes, notes[1:]):
        if b["_plucked"] or a["midi"] == b["midi"]:
            continue
        start = int(round(b["t"] / frame_t))
        a_start = int(round(a["t"] / frame_t))
        up = b["midi"] > a["midi"]
        lo, hi = (a["midi"] + 0.2, b["midi"]) if up else (b["midi"], a["midi"] - 0.2)
        k = start - 1
        last_val = midi[start] if start < len(midi) else b["midi"]
        while (k > start - max_back and k > a_start + min_frames and active[k] and lo < midi[k] < hi
               and (midi[k] <= last_val + 0.1 if up else midi[k] >= last_val - 0.1)):   # still moving one way
            last_val = midi[k]
            k -= 1
        new = k + 1
        if new < start:
            b["d"] = round(b["d"] + (start - new) * frame_t, 4)
            b["t"] = round(new * frame_t, 4)
            a["d"] = round(max(0.03, min(a["d"], b["t"] - a["t"])), 4)
    return notes


def _fix_octave_jumps(runs: list[list[int]], onset_frames: np.ndarray) -> list[list[int]]:
    """pYIN sometimes hops an octave mid-note. If two touching runs differ by 12 semitones with no
    re-attack between them, they're the same note: keep the pitch of the longer part."""
    onset_frames = np.asarray(onset_frames)
    out: list[list[int]] = []
    for r in runs:
        if out and out[-1][0] >= 0 and r[0] >= 0 and abs(out[-1][0] - r[0]) == 12:
            boundary = r[1]
            reattack = np.any(np.abs(onset_frames - boundary) <= 2) if onset_frames.size else False
            if not reattack:
                prev = out[-1]
                keep = prev[0] if (prev[2] - prev[1]) >= (r[2] - r[1]) else r[0]
                out[-1] = [keep, prev[1], r[2]]
                continue
        if out and out[-1][0] == r[0]:
            out[-1][2] = r[2]
        else:
            out.append(list(r))
    return out
