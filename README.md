# BassLane

Turn any song into a bass practice session. Paste a YouTube link (or drop in an audio file) and BassLane:

1. downloads the audio (yt-dlp) — or uses your file,
2. separates the bass from the band with Demucs (`htdemucs_ft` bass model, on your GPU),
3. transcribes the bass notes (pYIN pitch tracking + onset detection, tuning-offset correction),
4. finds the beat grid (librosa) and gently snaps notes to 16ths,
5. picks strings and frets that keep your hand in one place (Viterbi over string/fret choices),
6. gives you a practice page: scrolling tab, fretboard with the current and upcoming notes, a
   bass-free backing track, slow-down without pitch change, and A/B section loops.

Everything runs locally on `127.0.0.1`.

## Run it

Double-click `BassLane.cmd`, or:

```powershell
uv run python -m basslane
```

It opens http://127.0.0.1:8790. The first song downloads the separation model (~300 MB, cached).
On an RTX 5070 a 3½-minute song takes about 20 seconds end to end.

## Practice page keys

| Key | Action |
| --- | --- |
| Space | play / pause |
| ← / → | back / forward 5 s |
| `[` / `]` | loop start / end at the playhead |
| L | loop on / off |
| Shift-drag on the timeline | select a section to loop |

*Hear*: full song, band without bass (play along), or bass only (hear the part).
*Display → Sync* shifts the notes if they look early or late against what you hear.

## Use a real tab instead of the automatic one

Each analysed song card has **Find tab** links (Songsterr and Ultimate Guitar's Guitar Pro search)
and **Import tab**. Import a Guitar Pro file (`.gp5`, `.gp4`, `.gp3`; export `.gp`/`.gpx` files as
`.gp5` from Guitar Pro, TuxGuitar or Songsterr first). BassLane picks the bass track, unrolls the
repeats, and lines the tab up with the recording:

- pitch-class features of the separated bass vs. the tab, matched by dynamic time warping (copes
  with a different tempo, an intro the tab skips, and recordings tuned up or down to ±2 semitones),
- each note snapped to a detected pluck, notes in between placed by interpolation.

The tab's own strings, frets and bar numbers are used. **Use auto chart** switches back; the
audio-derived chart is kept in `chart_auto.json`. On the synthetic test the aligned notes land
within 50 ms of the truth 96–100% of the time (`uv run python -m tests.check_tab_alignment`).
D.S./coda jumps aren't followed yet.

## Accuracy

`uv run python -m tests.check_accuracy` scores the pipeline on a synthetic song with a known bass
line (exact notes, ±60 ms). Current results: ~98% note F1 on a clean bass track, ~97% from the full
mix after separation, 100% of matched pitches correct, and tuning offsets of ±40 cents handled.
Real recordings are harder: expect a good draft, with mistakes around slides, ghost notes,
very fast runs and octave doubling. String/fret choices are a playable suggestion, not necessarily
what the original bassist played.

## Layout

```
basslane/
  audio.py       yt-dlp download + bundled ffmpeg decode
  separate.py    Demucs bass stem + backing track
  transcribe.py  bass stem -> note events
  tab.py         notes -> string/fret, standard / drop D choice
  gptab.py       Guitar Pro file -> bass notes on a nominal timeline (repeats unrolled)
  align.py       tab timeline -> recording (chroma DTW + pluck snapping)
  pipeline.py    the whole job, chart.json / chart_auto.json, tab import, song metadata
  server.py      FastAPI: /api/songs, /media/<id>/..., static web app
web/             library page + practice page (vanilla JS, canvas)
tests/           synthetic song + accuracy check
data/songs/<id>/ source audio, mix/bass/backing wav, chart.json, meta.json (git-ignored)
```

## Roadmap

- **Phase 2 — play with your bass (in progress):** Rocksmith Real Tone cable input, tuner,
  level meter and hit/miss scoring are in the practice page; not yet tested with the real cable.
- **Phase 3 — polish:** note editor, techniques (slides, hammer-ons), difficulty levels,
  count-in, export to Guitar Pro / MIDI.
- **Phase 4 — optional desktop app** for lower monitoring latency (WASAPI exclusive / ASIO).

YouTube's terms don't allow downloading, so keep this as a personal tool on your own machine.

## License

MIT — see [LICENSE](LICENSE). The libraries BassLane uses (Demucs, librosa, yt-dlp, PyGuitarPro,
PyTorch and others) keep their own licenses.
