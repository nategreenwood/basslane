"""Check tab import + alignment on the synthetic riff.

The tab is written at 100 BPM with a one-bar rest; the audio is rendered at other tempos, with and
without detuning, and the aligned note starts are compared with the true ones.

    uv run python -m tests.check_tab_alignment
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from basslane.align import align_tab_best
from basslane.gptab import read_tab
from tests.synth_song import SR, bass_line, render
from tests.synth_tab import write_riff_tab


def run_case(tmp: Path, tab: dict, bpm: float, detune: float = 0.0, lead_s: float = 0.0, label: str = "") -> None:
    truth = bass_line(bpm=bpm)
    for n in truth:
        n["t"] += lead_s
    _, bass = render(truth, bpm=bpm, detune_cents=detune)
    wav = tmp / f"bass_{label}.wav"
    sf.write(wav, bass, SR)
    out = align_tab_best(tab, wav, len(bass) / SR)
    est = out["notes"]
    assert len(est) == len(truth), (len(est), len(truth))
    err = np.array([e["t"] - n["t"] for e, n in zip(est, truth)])
    pitch_ok = np.mean([e["midi"] == n["midi"] for e, n in zip(est, truth)])
    print(f"{label:<28} median |err| {np.median(np.abs(err)) * 1000:5.1f} ms, "
          f"95th {np.percentile(np.abs(err), 95) * 1000:6.1f} ms, within 50 ms {np.mean(np.abs(err) < 0.05):.0%}, "
          f"pitch {pitch_ok:.0%}, tuning {out['tuning']['name']}, stats {out['stats']}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        gp5 = tmp / "riff.gp5"
        write_riff_tab(gp5, bpm=100)
        tab = read_tab(gp5)
        run_case(tmp, tab, bpm=100, label="same tempo")
        run_case(tmp, tab, bpm=92, lead_s=3.0, label="92 BPM, 3 s extra intro")
        run_case(tmp, tab, bpm=112, label="112 BPM")
        # recording tuned a half step down: same frets, every pitch one semitone lower
        _ = tab
        down = {**tab, "notes": [dict(n) for n in tab["notes"]]}
        truth = bass_line(bpm=96)
        for n in truth:
            n["midi"] -= 1
        _, bass = render(truth, bpm=96)
        wav = tmp / "bass_down.wav"
        sf.write(wav, bass, SR)
        out = align_tab_best(down, wav, len(bass) / SR)
        err = np.array([e["t"] - n["t"] for e, n in zip(out["notes"], truth)])
        pitch_ok = np.mean([e["midi"] == n["midi"] for e, n in zip(out["notes"], truth)])
        print(f"{'half step down, 96 BPM':<28} median |err| {np.median(np.abs(err)) * 1000:5.1f} ms, "
              f"within 50 ms {np.mean(np.abs(err) < 0.05):.0%}, pitch {pitch_ok:.0%}, "
              f"tuning {out['tuning']['name']} {out['tuning']['names']}, frets kept "
              f"{all(e['fret'] == n['fret'] for e, n in zip(out['notes'], tab['notes']))}")


if __name__ == "__main__":
    main()
