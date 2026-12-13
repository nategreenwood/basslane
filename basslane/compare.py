"""Compare two charts of the same recording note by note: how much of a reference (an imported tab)
the automatic transcription found, and what kind of mistakes it made."""
from __future__ import annotations

import numpy as np

MATCH_S = 0.08  # notes this close in time are the same pluck


def compare_charts(ref: list[dict], test: list[dict], tol: float = MATCH_S,
                   ref_heard: list[bool] | None = None) -> dict:
    """ref = the tab, test = the auto chart. Each ref note is paired with at most one test note: the
    closest in time within `tol`, preferring the same pitch, then the same pitch an octave off.
    `ref_heard` (one flag per ref note, from audio_confirms) adds how many of the tab notes the
    recording itself confirms the auto chart found: tabs can be wrong, so this is the fairer score."""
    order = sorted(range(len(ref)), key=lambda i: ref[i]["t"])
    heard = [ref_heard[i] for i in order] if ref_heard is not None else None
    ref = [ref[i] for i in order]
    test = sorted(test, key=lambda n: n["t"])
    t_times = np.array([n["t"] for n in test])
    used = np.zeros(len(test), dtype=bool)
    pairs: list[tuple[dict, dict | None]] = []
    for r in ref:
        lo, hi = np.searchsorted(t_times, r["t"] - tol), np.searchsorted(t_times, r["t"] + tol, side="right")
        best, best_key = None, None
        for j in range(lo, hi):
            if used[j]:
                continue
            dm = abs(test[j]["midi"] - r["midi"])
            rank = 0 if dm == 0 else 1 if dm % 12 == 0 else 2
            key = (rank, abs(test[j]["t"] - r["t"]))
            if best_key is None or key < best_key:
                best, best_key = j, key
        if best is not None:
            used[best] = True
            pairs.append((r, test[best]))
        else:
            pairs.append((r, None))

    matched = [(r, t) for r, t in pairs if t is not None]
    exact = [(r, t) for r, t in matched if r["midi"] == t["midi"]]
    octave = [(r, t) for r, t in matched if r["midi"] != t["midi"] and (r["midi"] - t["midi"]) % 12 == 0]
    wrong = [(r, t) for r, t in matched if (r["midi"] - t["midi"]) % 12 != 0]
    same_place = [(r, t) for r, t in exact
                  if r.get("string") == t.get("string") is not None and r.get("fret") == t.get("fret")]
    offsets = [t["t"] - r["t"] for r, t in exact]
    n_ref, n_test = len(ref), len(test)
    recall = len(exact) / n_ref if n_ref else 0.0
    precision = len(exact) / n_test if n_test else 0.0
    f1 = 2 * recall * precision / (recall + precision) if recall + precision else 0.0
    extra: dict = {}
    if heard is not None:
        n_heard = sum(heard)
        got = sum(1 for (r, t), h in zip(pairs, heard) if h and t is not None and t["midi"] == r["midi"])
        extra = {"heardNotes": n_heard, "foundHeard": round(got / n_heard, 3) if n_heard else 0.0}
    return {
        **extra,
        "refNotes": n_ref,
        "testNotes": n_test,
        "found": round(recall, 3),            # share of the tab's notes the auto chart has, right pitch
        "extra": round(1 - precision, 3),     # share of auto notes that aren't in the tab
        "f1": round(f1, 3),
        "octaveOff": len(octave),
        "wrongPitch": len(wrong),
        "missed": n_ref - len(matched),
        "samePlace": round(len(same_place) / len(exact), 3) if exact else 0.0,  # same string and fret
        "medianOffsetMs": round(float(np.median(offsets)) * 1000, 1) if offsets else None,
        "pairs": pairs,
        "unmatchedTest": [test[j] for j in np.flatnonzero(~used)],
    }


def audio_agreement(notes: list[dict], bass_wav, chroma=None) -> float:
    """Share of notes whose pitch class is the strongest one in the bass stem while they sound: a check
    of a chart against the recording itself, which needs no second chart. Busy single-key songs score
    ~0.4 by chance; a well-aligned correct chart scores 0.75 or more."""
    flags = audio_confirms(notes, bass_wav, chroma)
    known = [f for f in flags if f is not None]
    return round(sum(known) / len(known), 3) if known else 0.0


CHROMA_SR, CHROMA_HOP = 22050, 512


def bass_chroma(bass_wav) -> np.ndarray:
    """Pitch-class energy of the bass stem over time, for audio_confirms (worth computing once when
    several charts are checked against the same recording)."""
    import librosa

    y, _ = librosa.load(str(bass_wav), sr=CHROMA_SR, mono=True)
    return librosa.feature.chroma_cqt(y=y, sr=CHROMA_SR, hop_length=CHROMA_HOP, fmin=librosa.note_to_hz("C1"),
                                      n_octaves=5, bins_per_octave=36)  # tuning: estimated from the audio


def audio_confirms(notes: list[dict], bass_wav, chroma: np.ndarray | None = None) -> list[bool | None]:
    """Per note: is its pitch class the strongest one in the bass stem while it sounds? (None: the note
    lies outside the recording.)"""
    if chroma is None:
        chroma = bass_chroma(bass_wav)
    sr, hop = CHROMA_SR, CHROMA_HOP
    out: list[bool | None] = []
    for n in notes:
        a = int((n["t"] + 0.03) * sr / hop)  # skip the attack
        b = max(a + 1, int((n["t"] + min(n["d"], 0.3)) * sr / hop))
        if a < 0 or b > chroma.shape[1]:
            out.append(None)
        else:
            out.append(bool(np.argmax(chroma[:, a:b].mean(axis=1)) == n["midi"] % 12))
    return out


def summary(result: dict) -> dict:
    """The JSON-safe part of compare_charts' result, for song metadata."""
    return {k: v for k, v in result.items() if k not in ("pairs", "unmatchedTest")}
