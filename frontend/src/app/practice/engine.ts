// Practice drawing and scoring: scrolling tab, fretboard with upcoming notes, timeline with the loop, hit/miss judging.
import { noteName } from '../format';
import { Chart, Note } from '../models';
import { Detection } from './bass-input';

const EARLY_S = 0.12; // a note counts if you play it this early...
const LATE_S = 0.25; // ...or this late (longer notes allow up to 0.4 s)
// lowest string first; 4-string basses use E A D G = entries 1-4, 5/6-string add low B / high C
const STRING_COLORS = ['#fb923c', '#38bdf8', '#a3e635', '#f472b6', '#c084fc', '#facc15'];
const MAX_FRET = 20;
const INLAYS = [3, 5, 7, 9, 15, 17, 19];

export interface Loop {
  a: number | null;
  b: number | null;
  on: boolean;
}

export interface Stats {
  hit: number;
  miss: number;
  streak: number;
  best: number;
}

export interface DrawSettings {
  zoom: number; // pixels per second on the tab
  showNames: boolean;
}

function rgba(hex: string, a: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
): void {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, Math.min(r, h / 2, w / 2));
}

/** index of the first element with key(el) >= value */
export function lowerBound<T>(
  arr: readonly T[],
  value: number,
  key: (x: T) => number = (x) => x as number,
): number {
  let lo = 0,
    hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (key(arr[mid]) < value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export class PracticeEngine {
  loop: Loop = { a: null, b: null, on: false };
  results = new Map<number, 'hit' | 'miss'>(); // note index -> result
  stats: Stats = { hit: 0, miss: 0, streak: 0, best: 0 };
  detected: Detection | null = null;
  /** the other chart's notes, outlined on the tab for comparison */
  ghost: Note[] | null = null;
  current: Note | null = null;
  next: Note | null = null;
  private judgeFrom = 0;
  private timelineCache: HTMLCanvasElement | null = null;

  constructor(
    readonly chart: Chart,
    private readonly tabCanvas: HTMLCanvasElement,
    private readonly fretCanvas: HTMLCanvasElement,
    private readonly timeline: HTMLCanvasElement,
  ) {}

  get nStr(): number {
    return this.chart.tuning?.midi?.length || 4;
  }

  /** colour of string s (0 = lowest); a 4-string keeps the same colours as the low strings of a 5/6 */
  color(s: number): string {
    const offset = this.nStr >= 5 ? 0 : 1;
    return STRING_COLORS[Math.min(STRING_COLORS.length - 1, s + offset)];
  }

  barInfo(beatIndex: number): { bar: number; beat: number } {
    // charts from an imported tab carry the tab's own bar and beat numbers (time signatures, repeats)
    const { beatBar, beatNum } = this.chart;
    if (beatBar && beatNum && beatIndex >= 0 && beatIndex < beatBar.length)
      return { bar: beatBar[beatIndex], beat: beatNum[beatIndex] };
    const rel = beatIndex - this.chart.downbeatPhase;
    const per = this.chart.beatsPerBar || 4;
    return { bar: Math.floor(rel / per) + 1, beat: (((rel % per) + per) % per) + 1 };
  }

  // ---------- scoring ----------
  resetJudging(from: number, all = false): void {
    this.judgeFrom = from;
    for (const [i] of this.results) {
      if (all || this.chart.notes[i].t >= from - 0.5) this.results.delete(i);
    }
  }

  resetScore(): void {
    this.stats = { hit: 0, miss: 0, streak: 0, best: 0 };
    this.resetJudging(0, true);
  }

  /** Mark notes hit while the detected pitch matches inside the timing window; missed once it passes. */
  judge(t: number, det: Detection): void {
    const notes = this.chart.notes;
    const s = this.stats;
    for (
      let i = lowerBound(notes, t - 2, (n) => n.t);
      i < notes.length && notes[i].t - EARLY_S <= t;
      i++
    ) {
      const n = notes[i];
      if (n.t < this.judgeFrom || this.results.has(i)) continue;
      const end = n.t + Math.max(LATE_S, Math.min(n.d, 0.4));
      // octave slips are a detector artefact on bass, not a player mistake
      const match =
        det.stable != null && (det.stable === n.midi || Math.abs(det.stable - n.midi) === 12);
      if (match) {
        this.results.set(i, 'hit');
        s.hit++;
        s.streak++;
        s.best = Math.max(s.best, s.streak);
      } else if (t > end) {
        this.results.set(i, 'miss');
        s.miss++;
        s.streak = 0;
      }
    }
  }

  // ---------- drawing ----------
  resize(): void {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [this.tabCanvas, this.fretCanvas, this.timeline]) {
      const w = Math.round(c.clientWidth * dpr),
        h = Math.round(c.clientHeight * dpr);
      if (w && (c.width !== w || c.height !== h)) {
        c.width = w;
        c.height = h;
      }
    }
    this.timelineCache = null;
  }

  /** t = chart time (audio time minus the sync offset), at = audio time */
  draw(t: number, at: number, settings: DrawSettings): void {
    this.drawTab(t, settings);
    this.drawFretboard(t);
    this.drawTimeline(at);
  }

  private ctx(canvas: HTMLCanvasElement): [CanvasRenderingContext2D, number, number] {
    const dpr = window.devicePixelRatio || 1;
    const ctx = canvas.getContext('2d')!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight);
    return [ctx, canvas.clientWidth, canvas.clientHeight];
  }

  private drawTab(t: number, settings: DrawSettings): void {
    const [ctx, W, H] = this.ctx(this.tabCanvas);
    const { notes, beats } = this.chart;
    const pps = settings.zoom;
    const labelW = 34,
      top = 30,
      bottom = 14;
    const gap = (H - top - bottom) / this.nStr;
    const yOf = (s: number) => top + (this.nStr - 1 - s) * gap + gap / 2;
    const nowX = labelW + (W - labelW) * 0.2;
    const xOf = (time: number) => nowX + (time - t) * pps;
    const t0 = t - (nowX - labelW) / pps,
      t1 = t + (W - nowX) / pps;

    // loop region
    const { a, b, on } = this.loop;
    if (a != null && b != null && b > a) {
      ctx.fillStyle = on ? 'rgba(45,212,191,.08)' : 'rgba(255,255,255,.04)';
      ctx.fillRect(
        Math.max(labelW, xOf(a)),
        top - 6,
        xOf(b) - Math.max(labelW, xOf(a)),
        H - top - bottom + 12,
      );
    }

    // beat and bar lines
    ctx.font = '11px Segoe UI, sans-serif';
    ctx.textAlign = 'left';
    for (let i = Math.max(0, lowerBound(beats, t0) - 1); i < beats.length && beats[i] <= t1; i++) {
      const x = xOf(beats[i]);
      if (x < labelW) continue;
      const { bar, beat } = this.barInfo(i);
      const isBar = beat === 1;
      ctx.strokeStyle = isBar ? 'rgba(255,255,255,.22)' : 'rgba(255,255,255,.07)';
      ctx.lineWidth = isBar ? 1.5 : 1;
      ctx.beginPath();
      ctx.moveTo(x, top - 4);
      ctx.lineTo(x, H - bottom + 4);
      ctx.stroke();
      if (isBar && bar > 0) {
        ctx.fillStyle = '#6b7480';
        ctx.fillText(String(bar), x + 4, top - 12);
      }
    }

    // strings
    for (let s = 0; s < this.nStr; s++) {
      const y = yOf(s);
      ctx.strokeStyle = rgba(this.color(s), 0.35);
      ctx.lineWidth = 1 + (this.nStr - 1 - s) * 0.5;
      ctx.beginPath();
      ctx.moveTo(labelW, y);
      ctx.lineTo(W, y);
      ctx.stroke();
      ctx.fillStyle = this.color(s);
      ctx.font = '600 14px Segoe UI, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(this.chart.tuning.names[s], labelW / 2, y + 5);
    }

    const headW = 30,
      headH = Math.min(26, gap * 0.8);

    // the other chart, as dashed outlines: around a note when both agree, on their own where they don't
    if (this.ghost) {
      const ghost = this.ghost;
      ctx.setLineDash([4, 3]);
      ctx.lineWidth = 1.5;
      ctx.font = '600 11px Segoe UI, sans-serif';
      ctx.textAlign = 'left';
      for (
        let i = lowerBound(ghost, t0 - 4, (n) => n.t);
        i < ghost.length && ghost[i].t <= t1;
        i++
      ) {
        const n = ghost[i];
        if (n.string >= this.nStr || n.t + n.d < t0) continue;
        const x = xOf(n.t),
          y = yOf(n.string);
        ctx.strokeStyle = 'rgba(231,235,240,.6)';
        roundRect(ctx, x - 4, y - headH / 2 - 4, headW + 8, headH + 8, 9);
        ctx.stroke();
        ctx.fillStyle = 'rgba(231,235,240,.75)';
        ctx.fillText(String(n.fret), x + headW + 6, y - headH / 2 + 4);
      }
      ctx.setLineDash([]);
    }

    // notes
    for (let i = lowerBound(notes, t0 - 4, (n) => n.t); i < notes.length && notes[i].t <= t1; i++) {
      const n = notes[i];
      if (n.t + n.d < t0) continue;
      const x = xOf(n.t),
        y = yOf(n.string),
        w = Math.max(headW, n.d * pps);
      const col = this.color(n.string);
      const active = n.t <= t && t < n.t + n.d;
      const past = n.t + n.d <= t;
      const result = this.results.get(i);
      ctx.globalAlpha = result === 'hit' ? 0.85 : past ? 0.3 : 1;
      // sustain tail
      if (w > headW) {
        ctx.fillStyle = rgba(col, 0.35);
        roundRect(ctx, x + headW / 2, y - 4, w - headW / 2, 8, 4);
        ctx.fill();
      }
      if (active) {
        ctx.shadowColor = col;
        ctx.shadowBlur = 18;
      }
      ctx.fillStyle = col;
      roundRect(ctx, x, y - headH / 2, headW, headH, 7);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = '#0b0e12';
      ctx.font = '700 14px Segoe UI, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(String(n.fret), x + headW / 2, y + 5);
      if (result) {
        ctx.strokeStyle = result === 'hit' ? '#4ade80' : '#f87171';
        ctx.lineWidth = 3;
        roundRect(ctx, x - 2, y - headH / 2 - 2, headW + 4, headH + 4, 8);
        ctx.stroke();
      }
      if (settings.showNames) {
        ctx.fillStyle = '#cbd5e1';
        ctx.font = '11px Segoe UI, sans-serif';
        ctx.fillText(noteName(n.midi), x + headW / 2, y + headH / 2 + 12);
      }
      ctx.globalAlpha = 1;
    }

    // now line
    const grad = ctx.createLinearGradient(nowX - 30, 0, nowX, 0);
    grad.addColorStop(0, 'rgba(45,212,191,0)');
    grad.addColorStop(1, 'rgba(45,212,191,.12)');
    ctx.fillStyle = grad;
    ctx.fillRect(nowX - 30, top - 6, 30, H - top - bottom + 12);
    ctx.strokeStyle = '#2dd4bf';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(nowX, top - 8);
    ctx.lineTo(nowX, H - bottom + 8);
    ctx.stroke();
  }

  private fretGeometry(W: number, H: number) {
    const nutX = 78,
      endX = W - 18;
    const span = 1 - Math.pow(2, -(MAX_FRET + 0.5) / 12);
    const wire = (f: number) => nutX + ((1 - Math.pow(2, -f / 12)) / span) * (endX - nutX);
    const top = 18,
      boardH = H - top - 30;
    const yOf = (s: number) =>
      top + boardH * (0.13 + (this.nStr - 1 - s) * (0.74 / Math.max(1, this.nStr - 1)));
    const xOfFret = (f: number) => (f === 0 ? nutX / 2 + 12 : (wire(f - 1) + wire(f)) / 2);
    return { nutX, endX, wire, top, boardH, yOf, xOfFret };
  }

  private drawFretboard(t: number): void {
    const [ctx, W, H] = this.ctx(this.fretCanvas);
    const g = this.fretGeometry(W, H);
    const { notes } = this.chart;

    // board
    ctx.fillStyle = '#1b1f26';
    ctx.fillRect(g.nutX, g.top, g.wire(MAX_FRET) - g.nutX + 6, g.boardH);
    // inlays
    ctx.fillStyle = '#2c333d';
    const midY = g.top + g.boardH / 2;
    for (const f of INLAYS) {
      ctx.beginPath();
      ctx.arc(g.xOfFret(f), midY, 6, 0, Math.PI * 2);
      ctx.fill();
    }
    for (const dy of [-g.boardH * 0.25, g.boardH * 0.25]) {
      ctx.beginPath();
      ctx.arc(g.xOfFret(12), midY + dy, 6, 0, Math.PI * 2);
      ctx.fill();
    }
    // frets + numbers
    ctx.font = '11px Segoe UI, sans-serif';
    ctx.textAlign = 'center';
    for (let f = 0; f <= MAX_FRET; f++) {
      const x = g.wire(f);
      ctx.strokeStyle = f === 0 ? '#d1d5db' : '#4b5563';
      ctx.lineWidth = f === 0 ? 5 : 2;
      ctx.beginPath();
      ctx.moveTo(x, g.top);
      ctx.lineTo(x, g.top + g.boardH);
      ctx.stroke();
      if (f > 0 && (INLAYS.includes(f) || f === 12 || f === 1)) {
        ctx.fillStyle = '#6b7480';
        ctx.fillText(String(f), g.xOfFret(f), g.top + g.boardH + 18);
      }
    }
    ctx.fillStyle = '#6b7480';
    ctx.fillText('open', g.xOfFret(0), g.top + g.boardH + 18);

    // which notes matter now
    let current: Note | null = null;
    const upcoming: Note[] = [];
    for (
      let i = lowerBound(notes, t - 4, (n) => n.t);
      i < notes.length && notes[i].t < t + 4;
      i++
    ) {
      const n = notes[i];
      if (n.t <= t && t < n.t + Math.max(n.d, 0.12)) current = n;
      else if (n.t > t && upcoming.length < 4) upcoming.push(n);
    }

    // strings (the next note's string glows a little)
    const nextString = upcoming[0]?.string;
    for (let s = 0; s < this.nStr; s++) {
      const y = g.yOf(s);
      const lit = (current && current.string === s) || nextString === s;
      ctx.strokeStyle = rgba(this.color(s), lit ? 0.9 : 0.45);
      ctx.lineWidth = 1.6 + (this.nStr - 1 - s) * 0.7;
      ctx.beginPath();
      ctx.moveTo(26, y);
      ctx.lineTo(g.wire(MAX_FRET) + 6, y);
      ctx.stroke();
      ctx.fillStyle = this.color(s);
      ctx.font = '600 13px Segoe UI, sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(this.chart.tuning.names[s], 6, y + 4.5);
    }

    // upcoming: outlined markers, closer notes stronger; the next one has a closing ring
    const seen = new Set(current ? [`${current.string}:${current.fret}`] : []);
    upcoming.forEach((n, k) => {
      const key = `${n.string}:${n.fret}`;
      const x = g.xOfFret(n.fret),
        y = g.yOf(n.string),
        col = this.color(n.string);
      if (k === 0) {
        const lead = Math.min(1, (n.t - t) / 1.2);
        ctx.strokeStyle = rgba(col, 0.9 - lead * 0.5);
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(x, y, 15 + lead * 38, 0, Math.PI * 2);
        ctx.stroke();
      }
      if (seen.has(key)) return;
      seen.add(key);
      const alpha = [0.95, 0.6, 0.4, 0.28][k];
      ctx.fillStyle = '#0f1216';
      ctx.beginPath();
      ctx.arc(x, y, 14, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = rgba(col, alpha);
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fillStyle = rgba(col, alpha);
      ctx.font = '700 13px Segoe UI, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(String(n.fret), x, y + 4.5);
    });

    if (current) {
      const x = g.xOfFret(current.fret),
        y = g.yOf(current.string),
        col = this.color(current.string);
      ctx.shadowColor = col;
      ctx.shadowBlur = 22;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(x, y, 16, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = '#0b0e12';
      ctx.font = '700 14px Segoe UI, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(String(current.fret), x, y + 5);
    }

    // where you're playing: the detected pitch, on the target note's string when it fits there
    const det = this.detected;
    if (det?.stable != null) {
      const opens = this.chart.tuning.midi;
      const target = current || upcoming[0];
      let pos: [number, number] | null = null;
      if (target) {
        const f = det.stable - opens[target.string];
        if (f >= 0 && f <= MAX_FRET) pos = [target.string, f];
      }
      if (!pos) {
        for (let s = 0; s < opens.length; s++) {
          const f = det.stable - opens[s];
          if (f >= 0 && f <= MAX_FRET && (!pos || f < pos[1])) pos = [s, f];
        }
      }
      if (pos) {
        const x = g.xOfFret(pos[1]),
          y = g.yOf(pos[0]);
        const onTarget = target && det.stable === target.midi;
        ctx.strokeStyle = onTarget ? '#4ade80' : '#f8fafc';
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(x, y - 21);
        ctx.lineTo(x + 21, y);
        ctx.lineTo(x, y + 21);
        ctx.lineTo(x - 21, y);
        ctx.closePath();
        ctx.stroke();
      }
    }

    this.current = current;
    this.next = upcoming[0] || null;
  }

  private drawTimeline(at: number): void {
    const [ctx, W, H] = this.ctx(this.timeline);
    const dur = this.chart.duration || 1;
    if (!this.timelineCache || this.timelineCache.width !== this.timeline.width) {
      // note density per string, drawn once
      const c = document.createElement('canvas');
      c.width = this.timeline.width;
      c.height = this.timeline.height;
      const cx = c.getContext('2d')!;
      const sx = c.width / dur,
        rowH = c.height / (this.nStr + 1);
      for (const n of this.chart.notes) {
        cx.fillStyle = rgba(this.color(n.string), 0.75);
        cx.fillRect(
          n.t * sx,
          rowH * (0.5 + (this.nStr - 1 - n.string)),
          Math.max(1, n.d * sx),
          rowH * 0.7,
        );
      }
      this.timelineCache = c;
    }
    ctx.drawImage(this.timelineCache, 0, 0, W, H);
    const { a, b, on } = this.loop;
    if (a != null && b != null) {
      ctx.fillStyle = on ? 'rgba(45,212,191,.18)' : 'rgba(255,255,255,.08)';
      ctx.fillRect((a / dur) * W, 0, ((b - a) / dur) * W, H);
    }
    const x = (at / dur) * W;
    ctx.fillStyle = '#2dd4bf';
    ctx.fillRect(x - 1, 0, 2, H);
  }

  /** "Bar 12, beat 3 · Now: A1 — E string, fret 5" */
  describe(t: number): string {
    const bi = lowerBound(this.chart.beats, t + 1e-6) - 1;
    let where = 'Intro';
    if (bi >= 0) {
      const { bar, beat } = this.barInfo(bi);
      where = bar > 0 ? `Bar ${bar}, beat ${beat}` : 'Pickup';
    }
    const desc = (n: Note) =>
      `${noteName(n.midi)} — ${this.chart.tuning.names[n.string]} string, ${n.fret === 0 ? 'open' : `fret ${n.fret}`}`;
    const parts = [where];
    if (this.current) parts.push(`Now: ${desc(this.current)}`);
    else if (this.next) parts.push(`Next: ${desc(this.next)}`);
    return parts.join(' · ');
  }
}
