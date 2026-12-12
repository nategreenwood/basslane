"""Read a Guitar Pro (GP3/GP4/GP5) file into a bass note list on a nominal timeline.

Repeats and alternate endings are unrolled; times come from the file's tempo, so they are only
nominal: `align.py` warps them onto the real recording.
"""
from __future__ import annotations

from pathlib import Path

import guitarpro
from guitarpro.models import NoteType

QUARTER = 960
MAX_UNROLLED_MEASURES = 4000
SUPPORTED_EXTS = {".gp3", ".gp4", ".gp5"}
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


class TabError(ValueError):
    """A problem with the tab file the user should see."""


def _tempo_value(mix) -> int | None:
    if mix is None or mix.tempo is None:
        return None
    value = getattr(mix.tempo, "value", mix.tempo)
    return int(value) if value and value > 0 else None


def list_tracks(song) -> list[dict]:
    return [
        {"index": i, "name": (t.name or f"Track {i + 1}").strip(), "strings": len(t.strings),
         "lowest": min((s.value for s in t.strings), default=0) + t.offset, "percussion": t.isPercussionTrack}
        for i, t in enumerate(song.tracks)
    ]


def pick_bass_track(song, track_index: int | None = None) -> int:
    tracks = list_tracks(song)
    if track_index is not None:
        if not 0 <= track_index < len(tracks):
            raise TabError(f"Track {track_index} doesn't exist; the file has {len(tracks)} tracks.")
        return track_index
    usable = [t for t in tracks if not t["percussion"] and t["strings"] > 0]
    named = [t for t in usable if "bass" in t["name"].lower()]
    if named:
        return named[0]["index"]
    low = sorted((t for t in usable if t["lowest"] < 36 and t["strings"] <= 6), key=lambda t: t["lowest"])
    if low:
        return low[0]["index"]
    names = ", ".join(f"{t['index']}: {t['name']}" for t in tracks)
    raise TabError(f"Couldn't find a bass track in this file. Tracks: {names}")


def unroll(headers) -> list[int]:
    """Measure indices in playing order, following repeats and alternate endings (D.S./coda ignored)."""
    order: list[int] = []
    i, start, passes = 0, 0, 1
    done: dict[int, int] = {}
    while i < len(headers) and len(order) < MAX_UNROLLED_MEASURES:
        h = headers[i]
        if h.isRepeatOpen and i != start:
            start, passes = i, 1
        if h.repeatAlternative and not (h.repeatAlternative >> (passes - 1)) & 1:
            i += 1
            continue
        order.append(i)
        if h.repeatClose > 0:
            if done.get(i, 0) < h.repeatClose:
                done[i] = done.get(i, 0) + 1
                passes += 1
                i = start
                continue
            done[i] = 0
            start, passes = i + 1, 1
        i += 1
    return order


def _tuning(track) -> dict:
    opens = sorted(s.value + track.offset for s in track.strings)
    return {
        "name": "From tab",
        "names": [NOTE_NAMES[m % 12] for m in opens],
        "midi": opens,
    }


def read_tab(path: Path, track_index: int | None = None) -> dict:
    """Returns {title, artist, track, tuning, notes, bars, beats, beatBar, beatNum, tempo} with times
    in nominal seconds."""
    if path.suffix.lower() not in SUPPORTED_EXTS:
        raise TabError(f"{path.suffix or 'This'} files aren't supported yet. Open the tab in Guitar Pro, "
                       "TuxGuitar or Songsterr and export it as .gp5 (or .gp4/.gp3).")
    try:
        song = guitarpro.parse(str(path))
    except Exception as exc:  # the parser raises many kinds of errors on bad files
        raise TabError(f"Couldn't read this Guitar Pro file ({exc.__class__.__name__}). "
                       "Try exporting it again as .gp5.") from exc

    ti = pick_bass_track(song, track_index)
    track = song.tracks[ti]
    n_strings = len(track.strings)
    headers = song.measureHeaders

    # tempo changes from any track, keyed by measure index and tick offset within the measure
    tempo_changes: dict[int, list[tuple[int, int]]] = {}
    for t in song.tracks:
        for mi, measure in enumerate(t.measures):
            for voice in measure.voices:
                for beat in voice.beats:
                    bpm = _tempo_value(beat.effect.mixTableChange if beat.effect else None)
                    if bpm:
                        tempo_changes.setdefault(mi, []).append((beat.start - measure.header.start, bpm))

    bpm = float(song.tempo or 120)
    clock = 0.0
    notes: list[dict] = []
    bars: list[dict] = []
    beats: list[float] = []
    beat_bar: list[int] = []
    beat_num: list[int] = []
    last_on_string: dict[int, dict] = {}

    def secs(ticks: int, at_bpm: float) -> float:
        return ticks / QUARTER * 60.0 / at_bpm

    for bar_no, mi in enumerate(unroll(headers), start=1):
        header = headers[mi]
        measure = track.measures[mi]
        length = header.length
        ts = header.timeSignature
        beat_ticks = QUARTER * 4 // ts.denominator.value
        changes = sorted(tempo_changes.get(mi, []))

        # piecewise tick->seconds inside this measure, honouring tempo changes
        segments = []  # (tick_from, seconds_at_tick_from, bpm)
        cur_bpm, t_sec, prev_tick = bpm, clock, 0
        for off, new_bpm in changes:
            off = max(0, min(length, off))
            t_sec += secs(off - prev_tick, cur_bpm)
            prev_tick, cur_bpm = off, float(new_bpm)
            segments.append((off, t_sec, cur_bpm))
        segments.insert(0, (0, clock, bpm))

        def at(tick: int) -> float:
            seg = segments[0]
            for s in segments:
                if s[0] <= tick:
                    seg = s
            return seg[1] + secs(tick - seg[0], seg[2])

        bars.append({"t": round(clock, 4), "number": bar_no, "source": mi + 1,
                     "sig": f"{ts.numerator}/{ts.denominator.value}"})
        for k in range(ts.numerator):
            beats.append(round(at(k * beat_ticks), 4))
            beat_bar.append(bar_no)
            beat_num.append(k + 1)

        for voice in measure.voices:
            for beat in voice.beats:
                off = beat.start - header.start
                start = at(off)
                end = at(min(length, off + beat.duration.time))
                for note in beat.notes:
                    s_idx = n_strings - note.string  # GP: string 1 = highest; ours: 0 = lowest
                    if not 0 <= s_idx < n_strings:
                        continue
                    if note.type == NoteType.tie:
                        prev = last_on_string.get(s_idx)
                        if prev is not None:
                            prev["d"] = round(end - prev["t"], 4)
                        continue
                    if note.type != NoteType.normal:
                        continue  # dead notes and rests
                    if note.effect and note.effect.isGrace:
                        continue
                    gs = track.strings[note.string - 1]
                    nt = {
                        "t": round(start, 4), "d": round(max(0.03, end - start), 4),
                        "midi": gs.value + track.offset + note.value,
                        "string": s_idx, "fret": note.value, "bar": bar_no,
                    }
                    notes.append(nt)
                    last_on_string[s_idx] = nt

        clock = at(length)
        bpm = segments[-1][2]

    notes.sort(key=lambda n: (n["t"], n["string"]))
    if not notes:
        raise TabError(f"The track \"{track.name}\" has no notes.")
    return {
        "title": song.title or "", "artist": song.artist or "",
        "track": {"index": ti, "name": (track.name or "").strip(), "tracks": list_tracks(song)},
        "tuning": _tuning(track), "tempo": float(song.tempo or 120),
        "notes": notes, "bars": bars, "beats": beats, "beatBar": beat_bar, "beatNum": beat_num,
        "duration": round(clock, 4),
    }
