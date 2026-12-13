"""Plain-text (ASCII) bass tab -> notes on a nominal timeline, in the same shape gptab.read_tab returns.

    G|-----------------|          string lines: a note name, a bar line, then dashes and frets
    D|--5h7--7---5-----|  x4      "x4" after a line: play the whole block 4 times
    A|-------------7---|          "x4" on its own line above a bar: play that bar 4 times
    D|-0---------------|          "[1:23]" before a block: where that section starts in the song

Text tabs don't carry rhythm, only spacing, so every character column gets the same length of time.
The length comes from the tab's timestamps when it has them, or from the song's tempo; aligning the
tab to the recording (align.py) then stretches it into place.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

NOTE_PC = {"C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7,
           "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAX_FRET = 24

# a string name, then a bar line ("G|--5--") or straight into the dashes ("G--5--")
_LABELLED = re.compile(r"^\s*([A-Ga-g][#b♯♭]?)\s*(?:[|:]|(?=-))(.*)$")
_STAMP = re.compile(r"\[(\d{1,2}):(\d{2})\]")
_REPEAT_ALONE = re.compile(r"^\s*(?:repeat\s*)?\(?\s*(?:x\s*(\d{1,2})|(\d{1,2})\s*x)\s*\)?\s*$", re.I)
_REPEAT_TAIL = re.compile(r"\|\s*\(?\s*(?:x\s*(\d{1,2})|(\d{1,2})\s*x)\s*\)?\s*$", re.I)
_MARKUP = re.compile(r"\[/?(tab|ch|chord)\]", re.I)
# hyphen-like characters (en/em dashes, minus, box-drawing lines, non-breaking hyphen) -> "-"
_DASHES = str.maketrans({c: "-" for c in "‐‑‒–—―−─━－"})


class TextTabError(ValueError):
    pass


@dataclass
class System:
    labels: list[str]               # top line first (highest string)
    rows: list[str]                 # the part of each line after its first bar line, padded to one width
    repeat: int = 1
    stamp: float | None = None
    bar_repeats: dict[int, int] = field(default_factory=dict)


def _note_pc(name: str) -> int | None:
    n = name.strip().replace("♯", "#").replace("♭", "b")
    if not n:
        return None
    key = n[0].upper() + n[1:].upper() if len(n) > 1 else n.upper()
    return NOTE_PC.get(key)


def tuning_from_names(names_low_to_high: list[str]) -> dict | None:
    """["D", "A", "D", "G"] -> Drop D on a 4-string (MIDI 26 33 38 43). The lowest string is put in
    the bass's low octave, each next string on the first matching pitch above the previous one."""
    pcs = [_note_pc(n) for n in names_low_to_high]
    if len(pcs) < 4 or any(p is None for p in pcs):
        return None
    lowest = pcs[0]
    midi = [next(m for m in range(21, 33) if m % 12 == lowest)]  # A0..G#1
    if len(pcs) >= 5 and midi[0] > 26:  # a 5-string's extra low string sits below E1
        midi[0] -= 12
    for p in pcs[1:]:
        m = midi[-1] + 1
        while m % 12 != p:
            m += 1
        midi.append(m)
    return {"names": [NAMES[m % 12] for m in midi], "midi": midi}


def _find_systems(text: str) -> list[System]:
    # sites draw tab lines with em/en dashes or box-drawing lines; each one is a single column
    text = text.translate(_DASHES)
    lines = _MARKUP.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).split("\n")
    systems: list[System] = []
    pending_stamp: float | None = None
    pending_repeat: tuple[int, int] | None = None  # (count, column) from a lone "x4" line
    i = 0
    while i < len(lines):
        line = lines[i]
        m = _LABELLED.match(line)
        if not (m and line.count("-") >= 3):
            stamp = _STAMP.search(line)
            if stamp:
                pending_stamp = int(stamp.group(1)) * 60 + int(stamp.group(2))
                line = _STAMP.sub("", line)
            rep = _REPEAT_ALONE.match(line)
            if rep:
                col = re.search(r"\d|x", line, re.I).start()
                pending_repeat = (int(rep.group(1) or rep.group(2)), col)
            elif line.strip() and not stamp:
                pending_repeat = None
            i += 1
            continue
        # a run of labelled tab lines
        run = []
        while i < len(lines):
            m = _LABELLED.match(lines[i])
            if not (m and lines[i].count("-") >= 3):
                break
            run.append(lines[i])
            i += 1
        # two blocks written with no blank line between: split where the top label comes back
        blocks, cur = [], []
        for ln in run:
            lab = _LABELLED.match(ln).group(1).upper()
            if cur and lab == _LABELLED.match(cur[0]).group(1).upper() and len(cur) >= 4:
                blocks.append(cur)
                cur = []
            cur.append(ln)
        blocks.append(cur)
        for block in blocks:
            if not 4 <= len(block) <= 6:
                continue
            sysm = _build_system(block, pending_repeat)
            sysm.stamp, pending_stamp, pending_repeat = pending_stamp, None, None
            systems.append(sysm)
    return systems


def _build_system(block: list[str], lone_repeat: tuple[int, int] | None) -> System:
    labels, rows, repeat = [], [], 1
    bar_col0 = None
    for ln in block:
        m = _LABELLED.match(ln)
        labels.append(m.group(1))
        start = m.start(2)                 # first column after the label's bar line
        bar_col0 = start if bar_col0 is None else bar_col0
        body = ln[start:]
        tail = _REPEAT_TAIL.search(body)
        if tail:
            repeat = max(repeat, int(tail.group(1) or tail.group(2)))
            body = body[: tail.start() + 1]
        rows.append(body.rstrip())
    width = max(len(r) for r in rows)
    rows = [r.ljust(width, "-") for r in rows]
    sysm = System(labels=labels, rows=rows, repeat=repeat)
    if lone_repeat:
        count, col = lone_repeat
        bars = _bar_ranges(rows)
        rel = col - bar_col0
        for k, (a, b) in enumerate(bars):
            if a <= rel < b + 1:
                sysm.bar_repeats[k] = count
                break
        else:
            sysm.repeat = max(sysm.repeat, count)
    return sysm


def _bar_ranges(rows: list[str]) -> list[tuple[int, int]]:
    """Column ranges between bar lines (a bar line is a column where most rows have '|')."""
    width = len(rows[0])
    cuts = [c for c in range(width) if sum(r[c] == "|" for r in rows) * 2 > len(rows)]
    edges = [-1] + cuts + [width]
    return [(a + 1, b) for a, b in zip(edges, edges[1:]) if b - a > 1]


def _row_notes(row: str) -> list[tuple[int, int]]:
    """(column, fret) for each note in one string's row. Dead notes (x) and techniques are skipped;
    the note after a hammer-on, pull-off or slide still counts as a note."""
    out, i = [], 0
    while i < len(row):
        if row[i].isdigit():
            j = i
            while j < len(row) and row[j].isdigit():
                j += 1
            digits = row[i:j]
            while digits:  # "57" written tight is 5 then 7 unless it reads as a real fret
                take = 2 if len(digits) >= 2 and int(digits[:2]) <= MAX_FRET else 1
                out.append((i, int(digits[:take])))
                i += take
                digits = digits[take:]
            i = j
        else:
            i += 1
    return out


def parse_text_tab(text: str, tuning_hint: list[str] | None = None, tempo_hint: float = 100.0,
                   title: str = "", artist: str = "") -> dict:
    systems = _find_systems(text)
    if not systems:
        raise TextTabError("No bass tab found: expected lines like 'G|--5--7--|' for each string.")
    n_str = statistics.mode(len(s.rows) for s in systems)
    systems = [s for s in systems if len(s.rows) == n_str]

    tuning = tuning_from_names(tuning_hint) if tuning_hint and len(tuning_hint) == n_str else None
    if tuning is None:
        tuning = tuning_from_names(list(reversed(systems[0].labels)))
    if tuning is None:
        tuning = tuning_from_names(["E", "A", "D", "G"] if n_str == 4 else ["B", "E", "A", "D", "G", "C"][:n_str])
    tuning["name"] = "From tab"

    # unroll repeats into chunks of columns: (system, column range)
    chunks: list[tuple[int, int, int]] = []
    for si, s in enumerate(systems):
        bars = _bar_ranges(s.rows) or [(0, len(s.rows[0]))]
        one_pass = []
        for k, (a, b) in enumerate(bars):
            one_pass += [(si, a, b)] * s.bar_repeats.get(k, 1)
        chunks += one_pass * s.repeat

    notes_by_sys = []
    for s in systems:
        found = []
        for line_i, row in enumerate(s.rows):
            string = n_str - 1 - line_i  # top line is the highest string
            found += [(col, string, fret) for col, fret in _row_notes(row)]
        notes_by_sys.append(sorted(found))

    # time per column: from the timestamps when there are some, else an 8th note per typical gap
    stamped = [(si, s.stamp) for si, s in enumerate(systems) if s.stamp is not None]
    col_s = None
    if len(stamped) >= 2:
        cols_from = []
        for (sa, ta), (sb, tb) in zip(stamped, stamped[1:]):
            cols = sum(b - a for si, a, b in chunks if sa <= si < sb)
            if cols > 0 and tb > ta:
                cols_from.append((tb - ta) / cols)
        if cols_from:
            col_s = statistics.median(cols_from)
    if col_s is None:
        gaps = [b[0] - a[0] for ns in notes_by_sys for a, b in zip(ns, ns[1:]) if b[0] > a[0]]
        typical = statistics.median(gaps) if gaps else 3
        col_s = (30.0 / max(40.0, tempo_hint)) / typical
    col_s = min(0.25, max(0.02, col_s))

    notes, sections = [], []
    clock = 0.0
    last_stamp = -1.0
    for si, a, b in chunks:
        s = systems[si]
        first_chunk_of_system = (not sections) or sections[-1]["system"] != si
        # a timestamp sets the clock, even back a little if the spacing guess ran long: each timestamped
        # section is aligned to the recording on its own. One earlier than the last is ignored.
        stamp = s.stamp if first_chunk_of_system and s.stamp is not None and s.stamp > last_stamp else None
        if stamp is not None:
            clock = float(stamp)
            last_stamp = stamp
        if first_chunk_of_system and (stamp is not None or not sections):
            sections.append({"start": clock, "stamp": stamp, "system": si})
        sections[-1]["system"] = si
        for col, string, fret in notes_by_sys[si]:
            if a <= col < b:
                notes.append({"t": round(clock + (col - a) * col_s, 4), "string": string, "fret": fret,
                              "midi": tuning["midi"][string] + fret, "sec": len(sections) - 1})
        clock += (b - a) * col_s
    if not notes:
        raise TextTabError("The tab has string lines but no fret numbers.")
    notes.sort(key=lambda n: (n["t"], n["string"]))
    for cur, nxt in zip(notes, notes[1:] + [None]):
        gap = (nxt["t"] - cur["t"]) if nxt and nxt["t"] > cur["t"] else 4 * col_s
        cur["d"] = round(min(1.0, max(col_s, gap)), 4)
    for k, sec in enumerate(sections):
        mine = [n["t"] + n["d"] for n in notes if n["sec"] == k]
        sec["end"] = max(mine) if mine else sec["start"]
        sec.pop("system", None)

    return {
        "title": title, "artist": artist,
        "track": {"index": 0, "name": "", "tracks": []},
        "tuning": tuning, "tempo": float(tempo_hint),
        "notes": notes, "bars": [], "beats": [], "beatBar": None, "beatNum": None,
        "duration": round(clock, 4),
        "sections": sections, "columnSeconds": round(col_s, 4),
    }
