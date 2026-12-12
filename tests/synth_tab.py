"""Write the synthetic riff (tests/synth_song.py) as a Guitar Pro 5 bass tab, using repeats."""
from __future__ import annotations

from pathlib import Path

import guitarpro as gp
from guitarpro.models import BeatStatus, NoteType

from basslane.tab import STANDARD_4, assign_tab
from tests.synth_song import bass_line

# note lengths in beats -> Guitar Pro duration values
_DUR = {1.0: 4, 0.5: 8, 2.0: 2}


def write_riff_tab(path: Path, bpm: int = 100) -> list[dict]:
    """Writes 4 bars inside a repeat played 4x (16 bars, like bass_line()) plus a 1-bar count-in
    rest. Returns the notes as they should come out of the parser, in order."""
    riffs = [
        [(28, 1), (28, .5), (31, .5), (33, 1), (35, .5), (38, .5)],
        [(40, .5), (40, .5), (38, .5), (35, .5), (33, 1), (31, 1)],
        [(45, .5), (43, .5), (40, 1), (47, .5), (45, .5), (43, 1)],
        [(36, 1), (36, .5), (38, .5), (40, .5), (43, .5), (52, 1)],
    ]
    song = gp.Song()
    song.title, song.artist, song.tempo = "Synth Riff Test", "BassLane tests", bpm
    track = song.tracks[0]
    track.name = "Bass"
    track.strings = [gp.GuitarString(i + 1, v) for i, v in enumerate(reversed(STANDARD_4["midi"]))]
    for _ in range(len(riffs)):
        song.newMeasure()

    # bar 1: a whole-bar rest (the synthetic audio also opens with silence)
    rest = gp.Beat(track.measures[0].voices[0], duration=gp.Duration(1), status=BeatStatus.rest)
    track.measures[0].voices[0].beats.append(rest)

    headers = song.measureHeaders
    headers[1].isRepeatOpen = True
    headers[4].repeatClose = 3
    for bar, riff in enumerate(riffs, start=1):
        voice = track.measures[bar].voices[0]
        placed = assign_tab([{"t": 0, "d": 0, "midi": m} for m, _ in riff])
        for (midi, beats), p in zip(riff, placed):
            beat = gp.Beat(voice, duration=gp.Duration(_DUR[beats]), status=BeatStatus.normal)
            beat.notes.append(gp.Note(beat, value=p["fret"], string=4 - p["string"], type=NoteType.normal))
            voice.beats.append(beat)
    gp.write(song, str(path))
    return bass_line()  # same pitches and order, 16 bars
