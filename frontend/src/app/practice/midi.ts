import { Chart, Note } from '../models';
import { BarGrid, barInfo } from './beats';

/** What the exporter reads from a chart. A full `Chart` fits, and tests can build one by hand. */
export type MidiChart = Pick<Chart, 'title' | 'tempo' | 'beats' | 'notes'> & BarGrid;

/** Ticks per beat: how finely MIDI time is divided (about 1 ms at 120 BPM). */
const PPQ = 480;
const BASS_PROGRAM = 33; // General MIDI "Electric Bass (finger)", counting from 0
const VELOCITY = 96; // charts don't record how hard a note was played
const MAX_TEMPO = 0xffffff; // tempo is stored in 3 bytes

/**
 * One thing that happens at a tick. A discriminated union: checking `kind` tells TypeScript which
 * other fields exist, so a tempo event can't be read as a note.
 */
type MidiEvent = { tick: number } & (
  | { kind: 'name'; text: string }
  | { kind: 'meter'; beats: number }
  | { kind: 'tempo'; microsPerBeat: number }
  | { kind: 'program'; program: number }
  | { kind: 'noteOff'; midi: number }
  | { kind: 'noteOn'; midi: number }
);

/** Order at the same tick. Offs go before ons, or re-plucking a pitch would silence the new note. */
const ORDER: Record<MidiEvent['kind'], number> = {
  name: 0,
  meter: 1,
  tempo: 2,
  program: 3,
  noteOff: 4,
  noteOn: 5,
};

/**
 * The chart as a Standard MIDI File (format 0). Time 0 is the start of the recording, bars follow
 * the detected beats, and the tempo changes at every beat so the notes stay in step with the audio.
 */
export function chartToMidi(chart: MidiChart): Uint8Array<ArrayBuffer> {
  const grid = beatGrid(chart);
  const events: MidiEvent[] = [
    { tick: 0, kind: 'name', text: chart.title || 'Bass' },
    { tick: 0, kind: 'program', program: BASS_PROGRAM },
    ...tempoEvents(grid),
    ...meterEvents(chart, grid),
    ...noteEvents(chart.notes, grid),
  ];
  events.sort((a, b) => a.tick - b.tick || ORDER[a.kind] - ORDER[b.kind]);

  const track: number[] = [];
  let tick = 0;
  for (const e of events) {
    track.push(...varLen(e.tick - tick), ...encode(e)); // times are stored as gaps between events
    tick = e.tick;
  }
  track.push(0, 0xff, 0x2f, 0); // end of track

  return new Uint8Array([
    ...ascii('MThd'),
    ...uint(6, 4), // header length
    ...uint(0, 2), // format 0: a single track
    ...uint(1, 2),
    ...uint(PPQ, 2),
    ...ascii('MTrk'),
    ...uint(track.length, 4),
    ...track,
  ]);
}

/** "Artist - Title.mid", without the characters Windows doesn't allow in file names. */
export function midiFileName(chart: Pick<Chart, 'title' | 'artist'>): string {
  const { artist = '', title = '' } = chart;
  // video titles often name the artist already
  const named = title.toLowerCase().includes(artist.toLowerCase());
  const name = named ? title : [artist, title].filter(Boolean).join(' - ');
  const safe = name
    .replace(/[\\/:*?"<>|\p{Cc}]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return `${safe || 'bass'}.mid`;
}

// ---------- time ----------

interface BeatGrid {
  /** seconds of each beat; beat `i` sits at tick `i * PPQ` */
  times: number[];
  /** each beat's index in `chart.beats`, counting on backwards for beats added in front */
  source: number[];
  /** typical seconds per beat, used after the last beat */
  gap: number;
  /** where the chart's beats pile up because a tab outlasts the recording (else Infinity) */
  end: number;
}

/**
 * Lining a tab up with a recording squeezes whatever falls outside the recording onto its first or
 * last moment, so several beats can share a time. MIDI beats need a length: keep one of each pile,
 * the last one at the start (the next beat follows on from it) and the first one at the end.
 */
function beatGrid(chart: MidiChart): BeatGrid {
  const all = chart.beats;
  const last = all.length ? all.indexOf(all[all.length - 1]) : -1;
  const source = all.map((_, i) => i).filter((i) => i === last || all[i + 1] > all[i]);
  const times = source.map((i) => all[i]);
  const end = last < all.length - 1 ? all[last] : Infinity;

  const gaps = times.slice(1).map((t, i) => t - times[i]);
  gaps.sort((a, b) => a - b);
  const gap = gaps.length ? gaps[gaps.length >> 1] : 60 / (chart.tempo || 120);
  if (!times.length) return { times: [0], source: [0], gap, end };

  // fill the time before the first beat with beats of about the usual length; if there's less than
  // half a beat of it, stretch the first beat back to 0 rather than add a very fast one
  const first = times[0];
  const lead = Math.round(first / gap);
  if (lead <= 0) times[0] = 0;
  for (let i = lead - 1; i >= 0; i--) {
    times.unshift((i * first) / lead);
    source.unshift(source[0] - 1);
  }
  return { times, source, gap, end };
}

/** Length in seconds of the beat starting at `times[i]`. */
const beatLength = ({ times, gap }: BeatGrid, i: number): number =>
  i + 1 < times.length ? times[i + 1] - times[i] : gap;

/** Seconds -> ticks: find the beat `t` falls in, then how far through that beat it is. */
function tickAt(grid: BeatGrid, t: number): number {
  let lo = 0;
  let hi = grid.times.length;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (grid.times[mid] <= t) lo = mid;
    else hi = mid;
  }
  return Math.max(0, Math.round((lo + (t - grid.times[lo]) / beatLength(grid, lo)) * PPQ));
}

// ---------- chart -> events ----------

function tempoEvents(grid: BeatGrid): MidiEvent[] {
  const events: MidiEvent[] = [];
  let last = 0;
  for (let i = 0; i < grid.times.length; i++) {
    const microsPerBeat = Math.min(MAX_TEMPO, Math.round(beatLength(grid, i) * 1e6));
    if (microsPerBeat !== last) events.push({ tick: i * PPQ, kind: 'tempo', microsPerBeat });
    last = microsPerBeat;
  }
  return events;
}

/** Time signatures: a short first bar if the lead-in needs one, then one wherever the bar length changes. */
function meterEvents(chart: MidiChart, { times, source }: BeatGrid): MidiEvent[] {
  const starts: number[] = [];
  source.forEach((beat, i) => {
    if (beat >= 0 && barInfo(chart, beat).beat === 1) starts.push(i);
  });

  const usual = chart.beatsPerBar || 4;
  const firstBar = starts.length > 1 ? starts[1] - starts[0] : usual;
  const short = (starts[0] ?? 0) % firstBar;
  const events: MidiEvent[] = [{ tick: 0, kind: 'meter', beats: short || firstBar }];
  if (short) events.push({ tick: short * PPQ, kind: 'meter', beats: firstBar });

  let current = firstBar;
  for (let i = 1; i < starts.length; i++) {
    // the last bar has no bar line after it and may be cut off: it's at least as long as we can see
    const beats =
      i + 1 < starts.length
        ? starts[i + 1] - starts[i]
        : Math.max(current, times.length - starts[i]);
    if (beats !== current) events.push({ tick: starts[i] * PPQ, kind: 'meter', beats });
    current = beats;
  }
  return events;
}

/**
 * Times where notes are squeezed together at either end of the recording (see `beatGrid`). The sign
 * is two pitches on one string at once, which a bass can't play.
 */
function pileUps(notes: readonly Note[]): Set<number> {
  const piles = new Set<number>();
  const pitchAt = new Map<string, number>(); // by time and string
  for (const { t, string, midi } of notes) {
    const key = `${t}/${string}`;
    if ((pitchAt.get(key) ?? midi) !== midi) piles.add(t);
    pitchAt.set(key, midi);
  }
  return piles;
}

function noteEvents(notes: readonly Note[], grid: BeatGrid): MidiEvent[] {
  const piles = pileUps(notes);
  const played: { midi: number; on: number; off: number }[] = [];
  const latest = new Map<number, (typeof played)[number]>(); // by pitch
  for (const n of [...notes].sort((a, b) => a.t - b.t)) {
    if (n.t >= grid.end) break;
    if (piles.has(n.t)) continue;
    const on = tickAt(grid, n.t);
    const note = { midi: n.midi, on, off: Math.max(on + 1, tickAt(grid, n.t + n.d)) };
    // MIDI has one on/off switch per pitch: end the previous note before starting it again
    const previous = latest.get(n.midi);
    if (previous && previous.off > on) previous.off = on;
    latest.set(n.midi, note);
    played.push(note);
  }
  return played
    .filter((n) => n.off > n.on)
    .flatMap(({ midi, on, off }): MidiEvent[] => [
      { tick: on, kind: 'noteOn', midi },
      { tick: off, kind: 'noteOff', midi },
    ]);
}

// ---------- events -> bytes ----------

/** The switch covers every `kind`, so adding one without encoding it is a compile error. */
function encode(e: MidiEvent): number[] {
  switch (e.kind) {
    case 'name': {
      const text = new TextEncoder().encode(e.text);
      return [0xff, 0x03, ...varLen(text.length), ...text];
    }
    case 'meter':
      return [0xff, 0x58, 4, e.beats, 2, 24, 8]; // beats / 2² (quarter notes), metronome defaults
    case 'tempo':
      return [0xff, 0x51, 3, ...uint(e.microsPerBeat, 3)];
    case 'program':
      return [0xc0, e.program];
    case 'noteOff':
      return [0x80, e.midi, 0];
    case 'noteOn':
      return [0x90, e.midi, VELOCITY];
  }
}

const ascii = (s: string): number[] => Array.from(s, (c) => c.charCodeAt(0));

/** Big-endian whole number in `size` bytes. */
const uint = (n: number, size: number): number[] =>
  Array.from({ length: size }, (_, i) => (n >>> (8 * (size - 1 - i))) & 0xff);

/** MIDI's variable-length number: 7 bits per byte, the top bit says "more to come". */
function varLen(n: number): number[] {
  const bytes = [n & 0x7f];
  for (let rest = n >>> 7; rest > 0; rest >>>= 7) bytes.unshift((rest & 0x7f) | 0x80);
  return bytes;
}
