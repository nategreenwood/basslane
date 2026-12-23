# BassLane

Turn any song into a bass practice session. Paste a YouTube link (or drop in an audio or video file,
plus a Guitar Pro tab if you have one) and BassLane:

1. downloads the audio (yt-dlp) — or uses your file,
2. separates the bass from the band with Demucs (`htdemucs_ft` bass model, on an NVIDIA GPU if you
   have one, otherwise on the CPU),
3. transcribes the bass notes (pYIN pitch tracking + onset detection, tuning-offset correction),
4. finds the beat grid (librosa) and gently snaps notes to 16ths,
5. picks strings and frets that keep your hand in one place (Viterbi over string/fret choices), and
   switches to Drop D when enough of the line sits below low E,
6. gives you a practice page: scrolling tab, fretboard with the current and upcoming notes, a
   bass-free backing track, slow-down without pitch change, A/B section loops, and the song's video
   in a window you can move, resize or dock, kept in step with the practice audio.

Everything runs locally on `127.0.0.1`.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org) (for building the web app).
Double-click `BassLane.cmd`, or:

```powershell
uv run python -m basslane
```

The first run installs the web app's packages and builds it (`frontend/` → `frontend/dist`); later
runs rebuild only when the web app's source has changed (`--rebuild` forces it). Then it opens
http://127.0.0.1:8790. The first song downloads the separation model (~300 MB, cached).
On an RTX 5070 a 3½-minute song takes about 20 seconds end to end and an 8-minute one under a
minute; on the CPU separation is much slower. Songs can be up to 20 minutes long.

If a song fails (a video that can't be downloaded, a file ffmpeg can't read), its card shows why and
a **Retry** button. Analysing the same song again gives the same result: the separation is seeded.

## Practice page keys

| Key | Action |
| --- | --- |
| Space | play / pause |
| ← / → | back / forward 5 s |
| `[` / `]` | loop start / end at the playhead |
| L | loop on / off |
| Shift-drag on the timeline | select a section to loop |
| V | show / hide the video |

*Hear*: full song, band without bass (play along), or bass only (hear the part).
*Display → Sync* shifts the notes if they look early or late against what you hear.

## Take the chart to a DAW

**MIDI** on the practice page downloads the chart you're practising (the tab or the auto chart) as a
`.mid` file. Its time 0 is the start of the recording and its tempo follows the detected beats, so in
a DAW that imports the file's tempo map the notes line up with the song's audio and sit on the bar
lines. Parts of a tab that fall outside the recording are left out. MIDI only knows pitches: strings and frets aren't in the file, every note is equally loud, and
a bar of 7/8 is written as 7/4 (the chart doesn't say which note value a beat is).

## Play along with your bass

Plug in a Rocksmith Real Tone cable (or any audio interface), pick it under **Bass input** and press
**Connect bass**. The bar shows your input level and a tuner (note and cents). While connected,
notes on the tab turn green when you hit them, with a running hit rate and streak; **Reset score**
starts over. **Hear my bass** plays your bass through the PC; it adds some delay, so use wired
headphones. Not yet tested with the real cable.

## The video

Songs from YouTube show the video in YouTube's own embedded player (muted, since you hear
BassLane's audio); uploaded video files play from disk. Drag the window's title bar to move it, its
bottom-right corner to resize it, or use its buttons: ↖ ↗ ↙ ↘ snap it to a corner, **Dock** puts it
above the tab, ⚙ has *Size*, *See-through* and *Video sync* (if the picture and sound don't line
up). Double-click the title bar to reset. The placement is remembered.

The video follows play, pause, seeks, loops and speed, normally within about 0.1 s. YouTube only
offers some speeds (usually 0.25 steps), so at 60–90% the video runs at the closest one and drifts
up to about 0.2 s either side of the music before it's put back (every 3–7 seconds).
Some videos can't be embedded; the window then links to YouTube instead.

## Use a real tab instead of the automatic one

If you already have a Guitar Pro tab, add it with the song: pick it with **+ Add a Guitar Pro tab**
(or drop it on the box with the song) before pressing Analyze, and it is lined up with the recording
as soon as the song has been analysed.

Each analysed song card has **Find tab** links (GuitarProTabs, Guitar Pro files with several versions
per song; and BigBassTabs, free plain-text bass tabs) and two ways to bring a tab in, **Tab from a
link** and **Guitar Pro file**:

- **Tab from a link** with a GuitarProTabs song page (`guitarprotabs.org/songs/artist/song`): BassLane
  reads the list of versions, downloads the most popular ones that have a bass track in a format it
  reads (.gp3/.gp4/.gp5; up to 4, one at a time), lines each up with the recording and keeps the
  one whose notes match the recording best. The card lists every version tried and how well it fit
  (on Schism the most downloaded version wasn't the best fit). A link to one version
  (`guitarprotabs.org/tabs/...`) imports just that file.
- **Tab from a link** with a text tab: paste the address of a public text bass tab (a BigBassTabs song page, an
  Ultimate Guitar "Bass Tabs" version, or any page showing the tab as plain text), or paste the tab
  text itself. String lines may be written `G|--5--`, `G:--5--` or `G--5--`, with plain or long
  dashes. BassLane reads
  that one page when you ask; it never searches or crawls tab sites. Tabs are other people's work:
  keep them for your own practice.
- **Guitar Pro file** (`.gp5`, `.gp4`, `.gp3`; export `.gp`/`.gpx` as `.gp5` from Guitar Pro,
  TuxGuitar or Songsterr first). BassLane picks the bass track and unrolls the repeats.
  Guitar Pro tabs are lined up twice, with two ways of weighing tempo changes in the warping, and the
  placement whose notes match the recording best is kept: on a very repetitive song (Kashmir) one
  squeezed the tab to the wrong tempo, on another (Schism) the other drifted into a quiet intro.

However it arrives, the tab is lined up with the recording: pitch-class features of the separated bass vs.
the tab, matched by dynamic time warping (copes with a different tempo, an intro the tab skips, and
recordings tuned ±2 semitones), then each note snapped to a detected pluck. Text tabs have no
rhythm, so their spacing is only a starting guess. Their `[m:ss]` timestamps are used when present:
BassLane finds how far this recording is offset from them (another release of the song, a longer
video intro) and lines up each timestamped section within its own stretch of the song. `x4` repeat
marks after a line or above a bar are followed.

Both charts are kept: **Remove tab** goes back to the auto chart alone, and a song with a tab can
have it replaced the same ways it was added. Switch between **The tab** and **Auto chart** on the song card or in practice
(*Chart*), and tick **Compare** to see the other chart's notes as dashed outlines on the tab. The
card shows how they compare: how many of the tab's notes the auto chart found, and how many notes of
each chart match the recording itself (the pitch is the strongest one while the note sounds; about
40% happens by chance in a one-key song), which tells you which to trust where they disagree.

`uv run python -m tests.compare_with_tab` prints a fuller report per song (by 30-second stretch,
octave and pitch mistakes, how many tab notes the recording confirms, the pitches and kinds of
notes the auto chart misses). On the Guitar Pro
synthetic test aligned notes land within 50 ms 98–100% of the time
(`uv run python -m tests.check_tab_alignment`; `tests.check_text_tab` checks the text parser).
D.S./coda jumps aren't followed yet.

## Accuracy

`uv run python -m tests.check_accuracy` scores the pipeline on a synthetic song with a known bass
line (exact notes, ±60 ms): 100% note F1 on a clean bass track and from the full mix after
separation, with tuning offsets of ±40 cents handled. `uv run python -m tests.check_legato` does
the same for a riff of hammer-ons, pull-offs, slides, fast runs and fast repeated notes (66/66,
clean and separated). Each check exits with an error when it drops below its pass mark (95%).

GitHub Actions runs the checks that don't need Demucs (`check_text_tab`, `check_tab_alignment`,
`check_accuracy --fast`, `check_legato`) and builds the web app on every pull request; `master`
only accepts pull requests that pass. Run the separation checks (`check_accuracy` without
`--fast`, `check_legato --mix`) locally before changing `separate.py` or the transcriber.

Real recordings are harder: expect a good draft, with mistakes around ghost notes, very fast
repeated notes on a sustained tone, and octave doubling. String/fret choices are a playable
suggestion, not necessarily what the original bassist played. When an imported tab disagrees with
the auto chart, check the card's "the recording confirms" figure before blaming either: on a real
song most disagreements were the tab's (notes written an octave off, repeats the recording holds,
guessed timing).

## Layout

```
basslane/
  audio.py       yt-dlp download + bundled ffmpeg decode
  separate.py    Demucs bass stem + backing track
  transcribe.py  bass stem -> note events
  tab.py         notes -> string/fret, standard / drop D choice
  gptab.py       Guitar Pro file -> bass notes on a nominal timeline (repeats unrolled)
  asciitab.py    text tab -> the same (repeat marks, timestamps, tuning from the string labels)
  tablink.py     read a tab from a link: text tabs (Ultimate Guitar, BigBassTabs, any <pre> tab)
                 and GuitarProTabs version lists + Guitar Pro downloads
  align.py       tab timeline -> recording (chroma DTW, per-section for timestamped text tabs,
                 pluck snapping)
  compare.py     auto chart vs. tab, and each chart vs. the recording
  pipeline.py    the whole job, chart_auto.json / chart_tab.json / chart.json (active), song metadata
  server.py      FastAPI: /api/songs, /media/<id>/..., serves the built web app
frontend/        Angular + TypeScript web app (built into frontend/dist)
  src/app/library/    song list, add a song, tab import
  src/app/practice/   practice page: engine.ts (canvas tab, fretboard, timeline, scoring),
                      bass-input.ts (cable input + YIN pitch), video-window.ts (synced video),
                      midi.ts (MIDI export)
tests/           synthetic songs + accuracy, legato, tab alignment and text-tab checks;
                 compare_with_tab.py reports auto chart vs. imported tab per song
data/songs/<id>/ source audio, mix/bass/backing wav, chart.json, meta.json (git-ignored)
```

### Working on the web app

```powershell
uv run python -m basslane --no-browser
```

```powershell
cd frontend; npm start
```

Code style is Prettier's (`frontend/.prettierrc`): `npm run format` tidies `src`, and CI fails a pull
request whose files aren't formatted (`npm run format:check`). Unit tests are `*.spec.ts` files next
to the code they test: `npm test` runs them with Vitest and reruns them as you edit.

`npm start` serves the app with live reload on http://localhost:4200 and forwards `/api` and
`/media` to the Python server on port 8790.

## Roadmap

- **Phase 2 — play with your bass (in progress):** Rocksmith Real Tone cable input, tuner,
  level meter and hit/miss scoring are in the practice page; not yet tested with the real cable.
- **Phase 3 — polish:** note editor, techniques (slides, hammer-ons), difficulty levels,
  count-in, export to Guitar Pro.
- **Phase 4 — optional desktop app** for lower monitoring latency (WASAPI exclusive / ASIO).

YouTube's terms don't allow downloading, so keep this as a personal tool on your own machine.

## License

MIT — see [LICENSE](LICENSE). The libraries BassLane uses (Demucs, librosa, yt-dlp, PyGuitarPro,
PyTorch and others) keep their own licenses.
