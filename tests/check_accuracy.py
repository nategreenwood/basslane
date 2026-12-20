"""Score the pipeline on a synthetic song with a known bass line.

    uv run python -m tests.check_accuracy            # clean bass stem + full pipeline (Demucs)
    uv run python -m tests.check_accuracy --fast     # skip Demucs
"""
from __future__ import annotations

import argparse
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from basslane.tab import assign_tab
from basslane.transcribe import transcribe_bass
from tests.synth_song import SR, bass_line, render


def score(truth: list[dict], est: list[dict], tol: float = 0.06) -> dict:
    used = set()
    hits = pitch_ok = 0
    for n in truth:
        best = None
        for j, e in enumerate(est):
            if j in used or abs(e["t"] - n["t"]) > tol:
                continue
            if best is None or abs(e["t"] - n["t"]) < abs(est[best]["t"] - n["t"]):
                best = j
        if best is not None:
            used.add(best)
            hits += 1
            pitch_ok += est[best]["midi"] == n["midi"]
    p = hits / max(1, len(est))
    r = hits / max(1, len(truth))
    return {
        "truth": len(truth), "found": len(est), "onset_precision": round(p, 3), "onset_recall": round(r, 3),
        "pitch_correct_of_matched": round(pitch_ok / max(1, hits), 3),
        "note_f1": round(2 * (pitch_ok / max(1, len(est))) * (pitch_ok / max(1, len(truth)))
                         / max(1e-9, (pitch_ok / max(1, len(est))) + (pitch_ok / max(1, len(truth)))), 3),
    }


# Pass marks, a little under today's results, so a real regression exits non-zero (CI relies on it).
PASS_F1 = 0.95


def require_f1(result: dict, what: str) -> None:
    if result["note_f1"] < PASS_F1:
        raise SystemExit(f"FAIL {what}: note F1 {result['note_f1']} is below {PASS_F1}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    args = ap.parse_args()

    truth = bass_line()
    mix, bass = render(truth)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sf.write(tmp / "bass_clean.wav", bass, SR)
        sf.write(tmp / "mix.wav", mix.T, SR, subtype="PCM_16")

        t0 = time.time()
        est, _ = transcribe_bass(tmp / "bass_clean.wav")
        clean = score(truth, est)
        print(f"clean bass stem   ({time.time() - t0:.1f}s):", clean)
        require_f1(clean, "clean bass stem")

        _, sharp = render(truth, detune_cents=40)
        sf.write(tmp / "bass_sharp.wav", sharp, SR)
        est_sharp, cents = transcribe_bass(tmp / "bass_sharp.wav")
        sharp_score = score(truth, est_sharp)
        print(f"clean, 40 cents sharp (detected {cents:+d}):", sharp_score)
        require_f1(sharp_score, "40 cents sharp")

        if not args.fast:
            from basslane.separate import separate_bass

            t0 = time.time()
            dev = separate_bass(tmp / "mix.wav", tmp / "bass.wav", tmp / "backing.wav")
            t_sep = time.time() - t0
            est, _ = transcribe_bass(tmp / "bass.wav")
            separated = score(truth, est)
            print(f"separated from mix ({dev}, separation {t_sep:.1f}s):", separated)
            require_f1(separated, "separated from mix")

        assign_tab(est)
        frets = [n["fret"] for n in est]
        print("tab: frets used", min(frets), "-", max(frets), "| strings used", sorted({n['string'] for n in est}))
        print("first notes:", [(round(n["t"], 2), n["midi"], f"s{n['string']}f{n['fret']}") for n in est[:10]])


if __name__ == "__main__":
    main()
