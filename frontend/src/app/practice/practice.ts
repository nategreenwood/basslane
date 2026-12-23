import {
  AfterViewInit,
  Component,
  ElementRef,
  OnDestroy,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { Router } from '@angular/router';
import { Api } from '../api.service';
import { clockTime, noteName } from '../format';
import { AudioKind, Chart, ChartSource, Song } from '../models';
import { SongHeader } from '../song-header.service';
import { BassInput } from './bass-input';
import { PracticeEngine, Stats } from './engine';
import { chartToMidi, midiFileName } from './midi';
import { VideoWindow } from './video-window';

const SPEEDS = [0.5, 0.6, 0.7, 0.8, 0.9, 1];
const sameStats = (a: Stats, b: Stats) =>
  a.hit === b.hit && a.miss === b.miss && a.streak === b.streak && a.best === b.best;

@Component({
  selector: 'app-practice',
  imports: [VideoWindow],
  templateUrl: './practice.html',
  host: { class: 'view practice', '(document:keydown)': 'onKey($event)' },
})
export class Practice implements AfterViewInit, OnDestroy {
  readonly id = input.required<string>();

  private readonly api = inject(Api);
  private readonly header = inject(SongHeader);
  private readonly router = inject(Router);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly audioRef = viewChild.required<ElementRef<HTMLAudioElement>>('audio');
  private readonly tabRef = viewChild.required<ElementRef<HTMLCanvasElement>>('tab');
  private readonly fretRef = viewChild.required<ElementRef<HTMLCanvasElement>>('fret');
  private readonly timelineRef = viewChild.required<ElementRef<HTMLCanvasElement>>('timeline');
  protected readonly videoWindow = viewChild(VideoWindow);

  protected readonly speeds = SPEEDS;
  protected readonly song = signal<Song | null>(null);
  protected readonly chartSource = signal<ChartSource>('audio');
  protected readonly compareOn = signal(false);
  protected readonly playing = signal(false);
  protected readonly speed = signal(1);
  protected readonly source = signal<AudioKind>('mix');
  protected readonly volume = signal(0.9);
  protected readonly zoom = signal(220);
  protected readonly offsetMs = signal(0);
  protected readonly showNames = signal(false);
  protected readonly loopUi = signal(
    { a: false, b: false, on: false },
    { equal: (x, y) => x.a === y.a && x.b === y.b && x.on === y.on },
  );

  protected readonly devices = signal<{ id: string; label: string }[]>([]);
  protected readonly deviceId = signal(localStorage.getItem('basslane.input') || '');
  protected readonly connected = signal(false);
  protected readonly monitor = signal(false);
  protected readonly meter = signal(0);
  protected readonly tuner = signal<{ note: string; cents: number; ok: boolean } | null>(null, {
    equal: (a, b) => a?.note === b?.note && a?.cents === b?.cents,
  });
  protected readonly stats = signal<Stats>(
    { hit: 0, miss: 0, streak: 0, best: 0 },
    { equal: sameStats },
  );
  protected readonly clock = signal('0:00 / 0:00');
  protected readonly nowNote = signal('');

  private engine: PracticeEngine | null = null;
  private readonly input = new BassInput();
  private raf = 0;
  private smooth = 0;
  private lastPerf = performance.now();
  private drag: { seek: true } | { from: number } | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private readonly onDeviceChange = () => this.fillDevices();

  private get audio(): HTMLAudioElement {
    return this.audioRef().nativeElement;
  }

  // ---------- lifecycle ----------
  async ngAfterViewInit(): Promise<void> {
    navigator.mediaDevices?.addEventListener?.('devicechange', this.onDeviceChange);
    this.fillDevices();
    let song: Song, chart: Chart;
    try {
      song = await this.api.song(this.id());
      if (song.status !== 'done') throw new Error("this song hasn't finished processing yet");
      chart = await this.api.chart(this.id());
    } catch (e) {
      alert(`Couldn't open this song: ${(e as Error).message}`);
      this.router.navigateByUrl('/');
      return;
    }
    this.song.set(song);
    this.chartSource.set(chart.source === 'tab' ? 'tab' : 'audio');
    this.useChart(chart);
    this.setSource(this.source(), 0);
    this.resizeObserver = new ResizeObserver(() => this.engine?.resize());
    this.resizeObserver.observe(this.host.nativeElement);
    this.raf = requestAnimationFrame(() => this.frame());
  }

  /** Show `chart`, keeping the loop and the playhead. */
  private useChart(chart: Chart): void {
    const song = this.song()!;
    const source =
      chart.source === 'tab'
        ? `from tab${chart.tabTrack ? ` (${chart.tabTrack})` : ''}`
        : 'auto chart';
    const tuning = `${(chart.tuning.name || 'Standard').toLowerCase()} tuning ${chart.tuning.names.join(' ')}`;
    this.header.show(
      chart.title || song.title,
      [
        chart.artist,
        source,
        `${Math.round(chart.tempo)} BPM`,
        `${chart.notes.length} notes`,
        tuning,
      ]
        .filter(Boolean)
        .join(' · '),
    );
    const loop = this.engine?.loop;
    const ghost = this.engine?.ghost ?? null;
    const engine = new PracticeEngine(
      chart,
      this.tabRef().nativeElement,
      this.fretRef().nativeElement,
      this.timelineRef().nativeElement,
    );
    if (loop) engine.loop = loop;
    engine.ghost = ghost;
    engine.resize();
    this.engine = engine;
  }

  /** Switch between the imported tab and the auto chart (and remember the choice for next time). */
  protected async switchChart(source: ChartSource): Promise<void> {
    const id = this.id();
    try {
      const [chart, song] = await Promise.all([
        this.api.chart(id, source),
        this.api.setChart(id, source),
      ]);
      this.song.set(song);
      this.chartSource.set(source);
      if (this.engine) this.engine.ghost = null;
      this.useChart(chart);
      if (this.compareOn()) await this.loadGhost();
    } catch (e) {
      alert(`Couldn't switch charts: ${(e as Error).message}`);
    }
  }

  protected async toggleCompare(on: boolean): Promise<void> {
    this.compareOn.set(on);
    if (on) await this.loadGhost();
    else if (this.engine) this.engine.ghost = null;
  }

  private async loadGhost(): Promise<void> {
    const other: ChartSource = this.chartSource() === 'tab' ? 'audio' : 'tab';
    const chart = await this.api.chart(this.id(), other);
    if (this.engine && this.compareOn()) this.engine.ghost = chart.notes;
  }

  protected readonly otherChartName = () => (this.chartSource() === 'tab' ? 'auto chart' : 'tab');

  ngOnDestroy(): void {
    cancelAnimationFrame(this.raf);
    this.audio.pause();
    this.audio.removeAttribute('src');
    this.input.stop();
    this.resizeObserver?.disconnect();
    navigator.mediaDevices?.removeEventListener?.('devicechange', this.onDeviceChange);
    this.header.hide();
  }

  private get chart(): Chart | null {
    return this.engine?.chart ?? null;
  }

  /** Download the chart being practised as a MIDI file, for a DAW or notation program. */
  protected exportMidi(): void {
    const chart = this.chart;
    if (!chart) return;
    const url = URL.createObjectURL(new Blob([chartToMidi(chart)], { type: 'audio/midi' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = midiFileName(chart);
    link.click();
    // the download has the data once it starts; free it a little later rather than race it
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  // ---------- audio ----------
  protected setSource(kind: AudioKind, at = this.audio.currentTime): void {
    this.source.set(kind);
    const chart = this.chart;
    if (!chart) return;
    const a = this.audio;
    const wasPlaying = !a.paused;
    a.pause();
    a.src = `/media/${this.id()}/${chart.audio[kind]}`;
    a.preservesPitch = true;
    a.defaultPlaybackRate = a.playbackRate = this.speed();
    a.volume = this.volume();
    a.addEventListener(
      'loadedmetadata',
      () => {
        a.currentTime = at || 0;
        if (wasPlaying) a.play();
      },
      { once: true },
    );
  }

  protected setSpeed(v: number): void {
    this.speed.set(v);
    this.audio.defaultPlaybackRate = this.audio.playbackRate = v;
  }

  protected setVolume(v: number): void {
    this.volume.set(v);
    this.audio.volume = v;
  }

  protected togglePlay(): void {
    if (!this.chart) return;
    if (this.audio.paused) this.audio.play();
    else this.audio.pause();
  }

  protected seek(t: number): void {
    const d = this.chart?.duration || this.audio.duration || 0;
    this.audio.currentTime = Math.max(0, Math.min(d, t));
    this.smooth = this.audio.currentTime;
    this.engine?.resetJudging(this.audio.currentTime);
  }

  protected skip(by: number): void {
    this.seek(this.audio.currentTime + by);
  }

  // ---------- loop ----------
  protected setLoopPoint(which: 'a' | 'b'): void {
    const loop = this.engine?.loop;
    if (!loop) return;
    loop[which] = this.audio.currentTime;
    if (loop.a != null && loop.b != null && loop.b < loop.a) [loop.a, loop.b] = [loop.b, loop.a];
    if (loop.a != null && loop.b != null && loop.b - loop.a > 0.3) loop.on = true;
    this.syncLoopUi();
  }

  protected toggleLoop(): void {
    const loop = this.engine?.loop;
    if (!loop) return;
    loop.on = !loop.on && loop.a != null && loop.b != null;
    this.syncLoopUi();
  }

  private syncLoopUi(): void {
    const loop = this.engine?.loop;
    if (loop) this.loopUi.set({ a: loop.a != null, b: loop.b != null, on: loop.on });
  }

  // ---------- timeline: click to jump, shift-drag to loop ----------
  private timeAt(e: PointerEvent): number {
    const r = this.timelineRef().nativeElement.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (this.chart?.duration || 0);
  }

  protected timelineDown(e: PointerEvent): void {
    if (!this.engine) return;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    const t = this.timeAt(e);
    if (e.shiftKey) {
      this.drag = { from: t };
      this.engine.loop = { a: t, b: t, on: false };
    } else {
      this.drag = { seek: true };
      this.seek(t);
    }
  }

  protected timelineMove(e: PointerEvent): void {
    if (!this.drag || !this.engine) return;
    const t = this.timeAt(e);
    if ('seek' in this.drag) this.seek(t);
    else {
      this.engine.loop.a = Math.min(this.drag.from, t);
      this.engine.loop.b = Math.max(this.drag.from, t);
    }
  }

  protected timelineUp(): void {
    const loop = this.engine?.loop;
    if (
      this.drag &&
      !('seek' in this.drag) &&
      loop &&
      loop.a != null &&
      loop.b != null &&
      loop.b - loop.a > 0.3
    ) {
      loop.on = true;
      this.seek(loop.a);
    }
    this.drag = null;
    this.syncLoopUi();
  }

  // ---------- keys ----------
  protected onKey(e: KeyboardEvent): void {
    if (!this.chart) return;
    const el = e.target as HTMLElement;
    if (el.matches?.('input, select, textarea') && (el as HTMLInputElement).type !== 'range')
      return;
    const k = e.key;
    if (k === ' ') {
      e.preventDefault();
      this.togglePlay();
    } else if (k === 'ArrowLeft') {
      e.preventDefault();
      this.skip(-5);
    } else if (k === 'ArrowRight') {
      e.preventDefault();
      this.skip(5);
    } else if (k === '[') this.setLoopPoint('a');
    else if (k === ']') this.setLoopPoint('b');
    else if (k === 'l' || k === 'L') this.toggleLoop();
    else if (k === 'v' || k === 'V') this.videoWindow()?.toggle();
  }

  // ---------- bass input ----------
  protected async toggleConnect(): Promise<void> {
    if (this.input.active) {
      this.input.stop();
      this.connected.set(false);
      this.tuner.set(null);
      this.meter.set(0);
      return;
    }
    try {
      await this.input.start(this.deviceId() || undefined);
      localStorage.setItem('basslane.input', this.deviceId());
      this.input.setMonitor(this.monitor());
      this.connected.set(true);
      await this.fillDevices(); // labels only appear once permission is granted
    } catch (e) {
      alert(`Couldn't open the bass input: ${(e as Error).message}`);
    }
  }

  protected setMonitor(on: boolean): void {
    this.monitor.set(on);
    this.input.setMonitor(on);
  }

  protected resetScore(): void {
    this.engine?.resetScore();
  }

  private async fillDevices(): Promise<void> {
    let devices: MediaDeviceInfo[];
    try {
      devices = await BassInput.devices();
    } catch {
      return;
    }
    const current = this.input.active
      ? this.input.stream?.getAudioTracks()[0]?.getSettings().deviceId
      : this.deviceId();
    this.devices.set(
      devices.map((d, i) => ({ id: d.deviceId, label: d.label || `Input ${i + 1}` })),
    );
    const cable = devices.find((d) => /rocksmith|real ?tone|guitar/i.test(d.label));
    if (current && devices.some((d) => d.deviceId === current)) this.deviceId.set(current);
    else if (cable) this.deviceId.set(cable.deviceId);
    else this.deviceId.set('');
  }

  // ---------- frame loop ----------
  /** audio.currentTime only updates every few frames; keep a smooth clock that tracks it. */
  private audioTime(): number {
    const a = this.audio;
    const at = a.currentTime;
    const p = performance.now();
    if (a.paused || a.seeking) {
      this.smooth = at;
    } else {
      let pred = this.smooth + ((p - this.lastPerf) / 1000) * a.playbackRate;
      const err = at - pred;
      pred = Math.abs(err) > 0.08 ? at : pred + err * 0.08;
      this.smooth = pred;
    }
    this.lastPerf = p;
    return this.smooth;
  }

  private frame(): void {
    this.raf = requestAnimationFrame(() => this.frame());
    const engine = this.engine;
    if (!engine) return;
    const loop = engine.loop;
    const at = this.audioTime();
    if (loop.on && loop.a != null && loop.b != null && loop.b > loop.a && at >= loop.b)
      this.seek(loop.a);
    const t = at - this.offsetMs() / 1000;
    if (this.input.active) {
      const det = this.input.read();
      engine.detected = det;
      if (!this.audio.paused) engine.judge(t - this.input.lag(), det);
      this.meter.set(Math.max(0, Math.min(100, ((det.level + 60) / 60) * 100)));
      this.tuner.set(
        det.midi != null
          ? { note: noteName(det.midi), cents: det.cents, ok: Math.abs(det.cents) <= 10 }
          : null,
      );
      this.stats.set({ ...engine.stats });
    } else {
      engine.detected = null;
    }
    engine.draw(t, at, { zoom: this.zoom(), showNames: this.showNames() });
    this.clock.set(`${clockTime(at)} / ${clockTime(engine.chart.duration)}`);
    this.nowNote.set(engine.describe(t));
    this.videoWindow()?.sync(at, !this.audio.paused, this.audio.playbackRate);
  }
}
