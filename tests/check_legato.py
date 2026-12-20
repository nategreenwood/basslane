"""How well does the transcriber catch notes that aren't plucked?

    uv run python -m tests.check_legato            # clean bass stem
    uv run python -m tests.check_legato --mix      # through Demucs, with drums and chords (slower)

A synthetic riff with hammer-ons, pull-offs, slides, fast 16th runs and fast repeated notes;
prints how many of each kind come out as a note at the right time (within 60 ms) and pitch.
"""
from __future__ import annotations

import argparse
import tempfile
from collections import Counter
from pathlib import Path

import soundfile as sf

from basslane.transcribe import transcribe_bass
from tests.check_accuracy import score
from tests.synth_song import SR, legato_line, render


def by_kind(truth: list[dict], est: list[dict], tol: float = 0.06) -> dict[str, str]:
    used: set[int] = set()
    total: Counter = Counter()
    ok: Counter = Counter()
    for n in truth:
        total[n["kind"]] += 1
        cands = [j for j, e in enumerate(est) if j not in used and abs(e["t"] - n["t"]) <= tol]
        if not cands:
            continue
        j = min(cands, key=lambda j: abs(est[j]["t"] - n["t"]))
        used.add(j)
        ok[n["kind"]] += est[j]["midi"] == n["midi"]
    return {k: f"{ok[k]}/{total[k]}" for k in total}


# Pass marks, a little under today's results, so a real regression exits non-zero (CI relies on it).
PASS_F1 = 0.95


def require_f1(result: dict, what: str) -> None:
    if result["note_f1"] < PASS_F1:
        raise SystemExit(f"FAIL {what}: note F1 {result['note_f1']} is below {PASS_F1}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mix", action="store_true")
    args = ap.parse_args()
    truth = legato_line()
    mix, bass = render(truth)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sf.write(tmp / "bass.wav", bass, SR)
        est, _ = transcribe_bass(tmp / "bass.wav")
        clean = score(truth, est)
        print("clean stem:", clean)
        print("  right note at the right time, by kind:", by_kind(truth, est))
        require_f1(clean, "clean stem")
        if args.mix:
            from basslane.separate import separate_bass

            sf.write(tmp / "mix.wav", mix.T, SR, subtype="PCM_16")
            separate_bass(tmp / "mix.wav", tmp / "sep.wav", tmp / "backing.wav")
            est, _ = transcribe_bass(tmp / "sep.wav")
            separated = score(truth, est)
            print("separated from mix:", separated)
            require_f1(separated, "separated from mix")
            print("  right note at the right time, by kind:", by_kind(truth, est))


if __name__ == "__main__":
    main()
