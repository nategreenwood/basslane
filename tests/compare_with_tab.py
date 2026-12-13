"""How does the auto chart compare with an imported tab, on a real recording?

    uv run python -m tests.compare_with_tab            # every song that has a tab
    uv run python -m tests.compare_with_tab <song id>

The tab is treated as the reference, but tabs can be wrong or written for another version of the song:
"matches the recording" checks each chart against the audio itself (is the note's pitch the strongest
one while it sounds?), which tells you which of the two to believe in each part of the song.
"""
from __future__ import annotations

import json
import sys
from collections import Counter

import numpy as np

from basslane import DATA_DIR
from basslane.compare import audio_agreement, audio_confirms, compare_charts

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
SEG_S = 30


def name(m: int) -> str:
    return f"{NAMES[m % 12]}{m // 12 - 1}"


def report(d) -> None:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    tab = json.loads((d / "chart_tab.json").read_text(encoding="utf-8"))
    auto = json.loads((d / "chart_auto.json").read_text(encoding="utf-8"))
    heard = audio_confirms(tab["notes"], d / "bass.wav")
    r = compare_charts(tab["notes"], auto["notes"], ref_heard=[bool(h) for h in heard])
    print(f"\n=== {meta.get('title')} ({d.name})")
    print(f"tab: {meta.get('tabLabel')}, {r['refNotes']} notes, {meta.get('tabMatch', 0):.0%} locked to a pluck; "
          f"auto chart: {r['testNotes']} notes")
    print(f"auto found {r['found']:.0%} of the tab's notes at the right pitch; {r['extra']:.0%} of auto notes aren't "
          f"in the tab; F1 {r['f1']:.2f}")
    print(f"of the {r['heardNotes']} tab notes the recording confirms, the auto chart found {r['foundHeard']:.0%}")
    print(f"mistakes among matched notes: {r['octaveOff']} an octave off, {r['wrongPitch']} another pitch; "
          f"{r['missed']} tab notes with no auto note within 80 ms")
    print(f"same string and fret when the pitch matches: {r['samePlace']:.0%}; "
          f"median timing (auto - tab): {r['medianOffsetMs']} ms")

    agree_tab = meta.get("agreeTab")
    agree_auto = meta.get("agreeAuto")
    if agree_tab is None:
        agree_tab = audio_agreement(tab["notes"], d / "bass.wav")
        agree_auto = audio_agreement(auto["notes"], d / "bass.wav")
    print(f"notes that match the recording: tab {agree_tab:.0%}, auto {agree_auto:.0%} (chance is around 40%)")

    # where in the song: per-segment found rate
    print(f"\nby {SEG_S} s   tab  auto  found  octave  other-pitch  missed")
    seg = lambda t: int(t // SEG_S) * SEG_S  # noqa: E731
    rows: dict[int, Counter] = {}
    for ref, test in r["pairs"]:
        c = rows.setdefault(seg(ref["t"]), Counter())
        c["tab"] += 1
        if test is None:
            c["missed"] += 1
        elif test["midi"] == ref["midi"]:
            c["found"] += 1
        elif (test["midi"] - ref["midi"]) % 12 == 0:
            c["octave"] += 1
        else:
            c["other"] += 1
    for n in auto["notes"]:
        rows.setdefault(seg(n["t"]), Counter())["auto"] += 1
    for s in sorted(rows):
        c = rows[s]
        found = c["found"] / c["tab"] if c["tab"] else float("nan")
        print(f"{s // 60:2d}:{s % 60:02d}   {c['tab']:4d}  {c['auto']:4d}  {found:5.0%}  {c['octave']:6d}  "
              f"{c['other']:11d}  {c['missed']:6d}")

    # what kind of notes the auto chart misses
    missed = [ref for ref, test in r["pairs"] if test is None]
    if missed:
        by_pitch = Counter(name(n["midi"]) for n in missed).most_common(8)
        print("\nmost-missed pitches:", ", ".join(f"{p} ×{k}" for p, k in by_pitch))
        gaps = []
        tab_sorted = sorted(tab["notes"], key=lambda n: n["t"])
        times = np.array([n["t"] for n in tab_sorted])
        for n in missed:
            i = int(np.searchsorted(times, n["t"]))
            if i > 0:
                gaps.append(n["t"] - times[i - 1])
        if gaps:
            g = np.array(gaps)
            print(f"time since the previous tab note for missed notes: median {np.median(g) * 1000:.0f} ms, "
                  f"{np.mean(g < 0.15):.0%} under 150 ms (fast runs, hammer-ons)")
    extra = r["unmatchedTest"]
    if extra:
        short = np.mean([n["d"] < 0.12 for n in extra])
        print(f"auto notes not in the tab: {len(extra)}, {short:.0%} shorter than 120 ms")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # tab names and symbols on a Windows console
    ids = sys.argv[1:] or sorted(p.parent.name for p in DATA_DIR.glob("*/chart_tab.json"))
    if not ids:
        print("No song has an imported tab yet.")
    for song_id in ids:
        report(DATA_DIR / song_id)


if __name__ == "__main__":
    main()
