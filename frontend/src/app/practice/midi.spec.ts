import { Note } from '../models';
import { chartToMidi, MidiChart, midiFileName } from './midi';

// ---------- a small MIDI reader, written separately from the exporter so it can check it ----------

interface PlayedNote {
  midi: number;
  start: number; // seconds, worked out from the tempo events
  end: number;
  tick: number;
}

interface ParsedMidi {
  format: number;
  ppq: number;
  name: string;
  notes: PlayedNote[];
  /** time signatures as [tick, beats per bar, note value] */
  meters: [number, number, number][];
}

function parseMidi(bytes: Uint8Array): ParsedMidi {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const text = (at: number, n: number) => new TextDecoder().decode(bytes.subarray(at, at + n));
  expect(text(0, 4)).toBe('MThd');
  expect(view.getUint32(4)).toBe(6);
  expect(view.getUint16(10)).toBe(1); // tracks
  expect(text(14, 4)).toBe('MTrk');
  expect(view.getUint32(18)).toBe(bytes.length - 22); // the track fills the rest of the file

  const out: ParsedMidi = {
    format: view.getUint16(8),
    ppq: view.getUint16(12),
    name: '',
    notes: [],
    meters: [],
  };
  let at = 22;
  let tick = 0;
  let seconds = 0;
  let secondsPerTick = 0.5 / out.ppq; // 120 BPM until a tempo event says otherwise
  let ended = false;
  const sounding = new Map<number, { start: number; tick: number }>();
  const varLen = (): number => {
    let v = 0;
    let b: number;
    do {
      b = bytes[at++];
      v = v * 128 + (b & 0x7f);
    } while (b & 0x80);
    return v;
  };

  while (at < bytes.length) {
    const delta = varLen();
    tick += delta;
    seconds += delta * secondsPerTick;
    const status = bytes[at++];
    if (status === 0xff) {
      const type = bytes[at++];
      const n = varLen();
      if (type === 0x03) out.name = text(at, n);
      if (type === 0x51)
        secondsPerTick = ((view.getUint16(at) << 8) | bytes[at + 2]) / 1e6 / out.ppq;
      if (type === 0x58) out.meters.push([tick, bytes[at], 2 ** bytes[at + 1]]);
      if (type === 0x2f) ended = true;
      at += n;
    } else if (status === 0xc0) {
      at += 1;
    } else if (status === 0x90) {
      const midi = bytes[at];
      expect(sounding.has(midi)).toBe(false); // the same pitch never starts twice
      sounding.set(midi, { start: seconds, tick });
      at += 2;
    } else if (status === 0x80) {
      const midi = bytes[at];
      const on = sounding.get(midi);
      if (!on) throw new Error(`note off without a note on: ${midi} at tick ${tick}`);
      sounding.delete(midi);
      out.notes.push({ midi, start: on.start, end: seconds, tick: on.tick });
      at += 2;
    } else {
      throw new Error(`unexpected status byte ${status.toString(16)}`);
    }
  }
  expect(ended).toBe(true);
  expect(sounding.size).toBe(0);
  out.notes.sort((a, b) => a.start - b.start);
  return out;
}

// ---------- charts ----------

const note = (t: number, d: number, midi = 40): Note => ({ t, d, midi, string: 0, fret: 0 });

const beatsEvery = (gap: number, count: number, from = 0): number[] =>
  Array.from({ length: count }, (_, i) => from + i * gap);

const chart = (over: Partial<MidiChart> = {}): MidiChart => ({
  tempo: 120,
  beats: beatsEvery(0.5, 9),
  downbeatPhase: 0,
  notes: [note(0, 0.25)],
  ...over,
});

const PPQ = 480;

describe('chartToMidi', () => {
  it('writes a format 0 file named after the song', () => {
    const midi = parseMidi(chartToMidi(chart({ title: 'Schïsm' })));
    expect(midi).toMatchObject({ format: 0, ppq: PPQ, name: 'Schïsm' });
  });

  it('puts notes on the beat they were played on', () => {
    const notes = [note(0, 0.25, 28), note(0.5, 0.25, 33), note(1.25, 0.25, 35)];
    const midi = parseMidi(chartToMidi(chart({ notes })));
    expect(midi.notes.map((n) => [n.midi, n.tick / PPQ])).toEqual([
      [28, 0],
      [33, 1],
      [35, 2.5],
    ]);
  });

  it('keeps to the recording when the band speeds up and slows down', () => {
    const beats = [0.7];
    for (let i = 0; i < 400; i++) beats.push(beats[i] + 0.5 + 0.06 * Math.sin(i / 7));
    const end = beats[beats.length - 1];
    // before the first beat, all through the song, and after the last beat
    const notes = Array.from({ length: 300 }, (_, i) => note((i * (end + 5)) / 300, 0.2));
    const midi = parseMidi(chartToMidi(chart({ beats, notes })));
    expect(midi.notes).toHaveLength(notes.length);
    midi.notes.forEach((n, i) => {
      expect(Math.abs(n.start - notes[i].t)).toBeLessThan(0.002);
      expect(Math.abs(n.end - notes[i].t - 0.2)).toBeLessThan(0.002);
    });
  });

  it('starts a bar on the first downbeat, after a short bar for the lead-in', () => {
    // 4 beats of silence, then a pickup beat: 5 beats before the first downbeat, so 1 + a full bar
    const lateStart = chart({ beats: beatsEvery(0.5, 12, 2), downbeatPhase: 1 });
    expect(parseMidi(chartToMidi(lateStart)).meters).toEqual([
      [0, 1, 4],
      [1 * PPQ, 4, 4],
    ]);
  });

  it('needs no short bar when the first beat is a downbeat', () => {
    expect(parseMidi(chartToMidi(chart())).meters).toEqual([[0, 4, 4]]);
  });

  it("follows an imported tab's changing bar lengths", () => {
    const beatNum = [1, 2, 3, 1, 2, 3, 1, 2, 1, 2, 3];
    const beatBar = [1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4];
    const tab = chart({ beats: beatsEvery(0.5, 11), beatNum, beatBar });
    expect(parseMidi(chartToMidi(tab)).meters).toEqual([
      [0, 3, 4],
      [6 * PPQ, 2, 4],
      [8 * PPQ, 3, 4],
    ]);
  });

  it('cuts a note short when the same pitch is plucked again', () => {
    const notes = [note(0, 1), note(0.5, 0.5)];
    const played = parseMidi(chartToMidi(chart({ notes }))).notes;
    expect(played).toHaveLength(2);
    expect(played[0].end).toBeCloseTo(0.5, 3);
    expect(played[1].end).toBeCloseTo(1, 3);
  });

  it('lets different pitches ring together', () => {
    const notes = [note(0, 1, 40), note(0.5, 0.5, 47)];
    const played = parseMidi(chartToMidi(chart({ notes }))).notes;
    expect(played[0].end).toBeCloseTo(1, 3);
  });

  it('leaves out the part of a tab that runs past the end of the recording', () => {
    // alignment squeezes everything after the recording's end onto its last moment
    const beats = [0, 0.5, 1, 1.5, 1.5, 1.5, 1.5];
    const notes = [note(0, 0.2), note(1, 0.2), note(1.5, 0.04, 40), note(1.5, 0.04, 45)];
    expect(parseMidi(chartToMidi(chart({ beats, notes }))).notes).toHaveLength(2);
  });

  it('keeps a tab whose first beats fall before the recording starts', () => {
    // the opening bar's first three beats are squeezed onto beat 4: bar 2 starts 0.5 s later
    const beats = [0.6, 0.6, 0.6, 0.6, 1.1, 1.6, 2.1, 2.6, 3.1];
    const beatNum = [1, 2, 3, 4, 1, 2, 3, 4, 1];
    const beatBar = [1, 1, 1, 1, 2, 2, 2, 2, 3];
    const notes = [note(1.1, 0.2), note(3.1, 0.2)];
    const midi = parseMidi(chartToMidi(chart({ beats, beatNum, beatBar, notes })));
    expect(midi.notes.map((n) => n.tick / PPQ)).toEqual([2, 6]);
    expect(midi.notes[0].start).toBeCloseTo(1.1, 3);
    expect(midi.meters).toEqual([
      [0, 2, 4],
      [2 * PPQ, 4, 4],
    ]);
  });

  it("leaves out a text tab's notes piled on the recording's last moment", () => {
    // text tabs use the beats heard in the recording, so only the notes show the pile
    const notes = [note(1, 0.2, 40), note(4.5, 0.04, 40), note(4.5, 0.04, 43), note(4.5, 0.04, 45)];
    expect(parseMidi(chartToMidi(chart({ notes }))).notes).toHaveLength(1);
  });

  it('keeps chords, and a note written twice', () => {
    const chord = [note(1, 0.2, 40), note(1, 0.2, 40), { ...note(1, 0.2, 47), string: 1 }];
    expect(parseMidi(chartToMidi(chart({ notes: chord }))).notes).toHaveLength(2);
  });

  it("doesn't squeeze a very fast beat in before an early first beat", () => {
    const early = chart({ beats: beatsEvery(0.5, 9, 0.05), notes: [note(0.55, 0.2)] });
    const midi = parseMidi(chartToMidi(early));
    expect(midi.meters).toEqual([[0, 4, 4]]);
    expect(midi.notes[0].tick).toBe(PPQ);
    expect(midi.notes[0].start).toBeCloseTo(0.55, 3);
  });

  it('falls back to a steady tempo when no beats were found', () => {
    const midi = parseMidi(chartToMidi(chart({ beats: [], tempo: 90, notes: [note(2, 0.5)] })));
    expect(midi.notes[0].start).toBeCloseTo(2, 2);
    expect(midi.notes[0].tick / PPQ).toBeCloseTo(3, 2);
  });
});

describe('midiFileName', () => {
  it('joins artist and title and drops characters Windows forbids', () => {
    expect(midiFileName({ artist: 'AC/DC', title: 'What? "Live"' })).toBe('AC DC - What Live.mid');
  });

  it("doesn't repeat an artist the title already names", () => {
    const names = { artist: 'TOOL', title: 'Tool - Schism' };
    expect(midiFileName(names)).toBe('Tool - Schism.mid');
  });

  it('copes with missing names', () => {
    expect(midiFileName({ title: 'Schism' })).toBe('Schism.mid');
    expect(midiFileName({})).toBe('bass.mid');
  });
});
