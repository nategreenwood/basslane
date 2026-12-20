import { Component, ElementRef, computed, effect, input, signal, viewChild } from '@angular/core';
import { YouTubePlayer } from '@angular/youtube-player';
import { VideoSource } from '../models';

type Corner = 'tl' | 'tr' | 'bl' | 'br';

export interface VideoSettings {
  visible: boolean;
  mode: 'float' | 'dock';
  x: number; // floating position (viewport px); x < 0 means "not placed yet"
  y: number;
  width: number;
  opacity: number;
  offsetMs: number; // positive = video shows later
}

const STORE_KEY = 'basslane.video';
const DEFAULTS: VideoSettings = {
  visible: true,
  mode: 'float',
  x: -1,
  y: -1,
  width: 400,
  opacity: 1,
  offsetMs: 0,
};
const MARGIN = 16;
const TOP_MIN = 64; // keep clear of the top bar
const BAR_H = 30; // the window's own title bar
const MIN_W = 200;
const SYNC_TOLERANCE_S = 0.25; // video and audio at the same rate: only seek on real slips (buffering, a stall)
const SETTLED_S = 0.08; // at the same rate, an offset bigger than this that lasts a second gets fixed
const DRIFT_TOLERANCE_S = 0.18; // rates differ: let the video wander this far either side before a jump

const YT_ERRORS: Record<number, string> = {
  2: "YouTube didn't accept this video id.",
  5: "This video can't be played in the embedded player.",
  100: 'This video was removed or made private.',
  101: "The video's owner doesn't allow it to be shown on other sites.",
  150: "The video's owner doesn't allow it to be shown on other sites.",
  153: 'YouTube refused the embedded player.',
};

/**
 * YouTube only plays at the speeds in `available` (usually 0.25, 0.5, 0.75, 1, ... 2), but practice audio can
 * run at any speed (0.6, 0.7, 0.9 ...). Pick the rate the muted video runs at; syncYouTube() absorbs the rest
 * by re-seeking.
 *
 * The closest rate means the slowest drift, so the fewest jumps. On a tie, the faster one: a picture slightly
 * ahead of the sound is less noticeable than one behind it.
 */
export function chooseYouTubeRate(available: readonly number[], wanted: number): number {
  const rates = available.length ? available : [1];
  let best = rates[0];
  for (const r of rates) {
    const d = Math.abs(r - wanted),
      bd = Math.abs(best - wanted);
    if (d < bd - 1e-9 || (Math.abs(d - bd) <= 1e-9 && r > best)) best = r;
  }
  return best;
}

function load(): VideoSettings {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(STORE_KEY) || '{}') };
  } catch {
    return { ...DEFAULTS };
  }
}

/**
 * The song's video in a window that floats over the practice view (drag it, snap it to a corner, resize it)
 * or docks above the tab. It is muted and follows the practice audio: play, pause, seeks, loops and speed.
 */
@Component({
  selector: 'app-video-window',
  imports: [YouTubePlayer],
  templateUrl: './video-window.html',
  styleUrl: './video-window.css',
  host: {
    '[hidden]': '!s().visible',
    '[class.floating]': "s().mode === 'float'",
    '[class.docked]': "s().mode === 'dock'",
    '[class.busy]': 'gesture() !== null',
    '[style.left.px]': "s().mode === 'float' ? s().x : null",
    '[style.top.px]': "s().mode === 'float' ? s().y : null",
    '[style.width.px]': 's().width',
    '[style.opacity]': 's().opacity',
    '(window:resize)': 'clampToViewport()',
  },
})
export class VideoWindow {
  readonly source = input.required<VideoSource>();

  protected readonly s = signal<VideoSettings>(load());
  protected readonly showSettings = signal(false);
  protected readonly gesture = signal<'move' | 'resize' | null>(null);
  protected readonly errorText = signal('');
  protected readonly screenW = computed(() => this.s().width - 2); // inside the 1px border
  protected readonly screenH = computed(() => Math.round((this.screenW() * 9) / 16));
  protected readonly maxWidth = computed(() =>
    Math.max(MIN_W, Math.floor(window.innerWidth - 2 * MARGIN)),
  );
  protected readonly playerVars: YT.PlayerVars = {
    controls: 0, // BassLane's own transport drives the video
    disablekb: 1,
    playsinline: 1,
    rel: 0,
    iv_load_policy: 3,
    fs: 0,
  };

  private readonly yt = viewChild(YouTubePlayer);
  private readonly fileVideo = viewChild<ElementRef<HTMLVideoElement>>('fileVideo');
  private ytReady = false;
  private rates: number[] = [1];
  private lastCheck = 0;
  private lastSeek = 0;
  private seekLead = 0.25; // seconds a playing YouTube video needs to resume after a seek; adapts below
  private measureAfterSeek = false;
  private offSince = 0; // when the video first went more than SETTLED_S off at the same rate (0 = it isn't)
  private intendedBehind = 0; // where the last seek meant to put the video relative to the audio (s, + = behind)

  constructor(private readonly host: ElementRef<HTMLElement>) {
    effect(() => localStorage.setItem(STORE_KEY, JSON.stringify(this.s())));
    if (this.s().x < 0) queueMicrotask(() => this.snap('br'));
    else queueMicrotask(() => this.clampToViewport());
  }

  get visible(): boolean {
    return this.s().visible;
  }

  toggle(): void {
    this.update({ visible: !this.s().visible });
    this.ytReady = false;
    if (this.s().visible) queueMicrotask(() => this.clampToViewport());
  }

  // ---------- placement ----------
  private update(patch: Partial<VideoSettings>): void {
    this.s.update((s) => ({ ...s, ...patch }));
  }

  private windowHeight(width = this.s().width): number {
    return BAR_H + Math.round(((width - 2) * 9) / 16) + 2 + (this.showSettings() ? 74 : 0);
  }

  protected snap(corner: Corner): void {
    const w = Math.min(this.s().width, this.maxWidth());
    const h = this.windowHeight(w);
    const x = corner.endsWith('l') ? MARGIN : window.innerWidth - w - MARGIN;
    const y = corner.startsWith('t') ? TOP_MIN + MARGIN : window.innerHeight - h - MARGIN;
    this.update({ mode: 'float', width: w, x, y: Math.max(TOP_MIN, y) });
  }

  protected toggleDock(): void {
    if (this.s().mode === 'dock') this.snap('br');
    else this.update({ mode: 'dock' });
  }

  protected setWidth(width: number): void {
    const w = Math.max(MIN_W, Math.min(this.maxWidth(), Math.round(width)));
    this.update({ width: w });
    this.clampToViewport();
  }

  clampToViewport(): void {
    const s = this.s();
    if (s.mode !== 'float' || s.x < 0) return;
    const w = Math.min(s.width, this.maxWidth());
    const x = Math.max(0, Math.min(window.innerWidth - w, s.x));
    const y = Math.max(TOP_MIN, Math.min(window.innerHeight - BAR_H, s.y));
    if (x !== s.x || y !== s.y || w !== s.width) this.update({ x, y, width: w });
  }

  /** Drag the title bar to move; dragging a docked window lifts it out where it is. */
  protected startMove(ev: PointerEvent): void {
    if (ev.button !== 0) return;
    const el = this.host.nativeElement;
    const r = el.getBoundingClientRect();
    if (this.s().mode === 'dock') this.update({ mode: 'float', x: r.left, y: r.top });
    const dx = ev.clientX - r.left,
      dy = ev.clientY - r.top;
    this.track(ev, 'move', (e) => {
      const w = this.s().width;
      this.update({
        x: Math.max(0, Math.min(window.innerWidth - w, e.clientX - dx)),
        y: Math.max(TOP_MIN, Math.min(window.innerHeight - BAR_H, e.clientY - dy)),
      });
    });
  }

  /** Drag the corner grip to resize (16:9 is kept). */
  protected startResize(ev: PointerEvent): void {
    if (ev.button !== 0) return;
    const startW = this.s().width,
      startX = ev.clientX;
    this.track(ev, 'resize', (e) => this.setWidth(startW + (e.clientX - startX)));
  }

  private track(
    ev: PointerEvent,
    kind: 'move' | 'resize',
    onMove: (e: PointerEvent) => void,
  ): void {
    ev.preventDefault();
    const target = ev.currentTarget as HTMLElement;
    target.setPointerCapture(ev.pointerId);
    this.gesture.set(kind); // the iframe stops eating pointer events while this is set
    const move = (e: PointerEvent) => onMove(e);
    const end = () => {
      target.removeEventListener('pointermove', move);
      target.removeEventListener('pointerup', end);
      target.removeEventListener('pointercancel', end);
      this.gesture.set(null);
    };
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', end);
    target.addEventListener('pointercancel', end);
  }

  protected resetPlacement(): void {
    this.update({ width: DEFAULTS.width, opacity: DEFAULTS.opacity });
    this.snap('br');
  }

  protected setOffset(ms: number): void {
    this.update({ offsetMs: ms });
  }

  protected setOpacity(v: number): void {
    this.update({ opacity: v });
  }

  protected toggleSettings(): void {
    this.showSettings.update((v) => !v);
    queueMicrotask(() => this.clampToViewport());
  }

  // ---------- YouTube player ----------
  protected onReady(): void {
    const p = this.yt();
    if (!p) return;
    p.mute(); // the practice audio (with or without the bass) is what you hear
    this.rates = p.getAvailablePlaybackRates() || [1];
    this.ytReady = true;
    this.errorText.set('');
  }

  protected onError(ev: YT.OnErrorEvent): void {
    this.errorText.set(
      YT_ERRORS[ev.data as number] || `The video couldn't be played (YouTube error ${ev.data}).`,
    );
  }

  protected youtubeUrl(): string {
    const src = this.source();
    return src.kind === 'youtube' ? `https://www.youtube.com/watch?v=${src.id}` : '';
  }

  protected onFileMeta(): void {
    const el = this.fileVideo()?.nativeElement;
    if (el && !el.videoWidth) this.errorText.set('This file has no picture, only sound.');
  }

  // ---------- sync ----------
  /** Called every animation frame with the practice audio's clock. */
  sync(audioTime: number, playing: boolean, rate: number): void {
    if (!this.s().visible || this.errorText()) return;
    const target = Math.max(0, audioTime - this.s().offsetMs / 1000);
    const now = performance.now();
    if (this.source().kind === 'file') this.syncFile(target, playing, rate, now);
    else this.syncYouTube(target, playing, rate, now);
  }

  private syncFile(target: number, playing: boolean, rate: number, now: number): void {
    const el = this.fileVideo()?.nativeElement;
    if (!el || el.readyState < 1) return;
    el.muted = true;
    if (el.playbackRate !== rate) el.playbackRate = rate;
    const drift = el.currentTime - target;
    if (playing) {
      if (el.paused) el.play().catch(() => {});
      if (Math.abs(drift) > 0.12 && now - this.lastSeek > 400) {
        el.currentTime = target;
        this.lastSeek = now;
      }
    } else {
      if (!el.paused) el.pause();
      if (Math.abs(drift) > 0.04) el.currentTime = target;
    }
  }

  private syncYouTube(target: number, playing: boolean, rate: number, now: number): void {
    const p = this.yt();
    if (!p || !this.ytReady || now - this.lastCheck < 120) return; // each call is a message to the iframe
    this.lastCheck = now;
    const state = p.getPlayerState(); // -1 unstarted, 0 ended, 1 playing, 2 paused, 3 buffering, 5 cued
    const vt = p.getCurrentTime();
    if (playing) {
      const want = chooseYouTubeRate(this.rates, rate);
      if (p.getPlaybackRate() !== want) p.setPlaybackRate(want);
      if (state !== 1 && state !== 3) {
        p.playVideo();
        return;
      }
      if (state !== 1) return;
      const behind = target - vt;
      // seconds the video gains on the audio per second when YouTube can't match the speed exactly
      const slip = p.getPlaybackRate() - rate;
      if (this.measureAfterSeek && now - this.lastSeek > 600) {
        // learn how long this video takes to get going again after a seek
        const expected = this.intendedBehind - (slip * (now - this.lastSeek)) / 1000;
        this.seekLead = Math.max(0, Math.min(1.5, this.seekLead + (behind - expected) * 0.7));
        this.measureAfterSeek = false;
      }
      const sameRate = Math.abs(slip) < 1e-3;
      const tolerance = sameRate ? SYNC_TOLERANCE_S : DRIFT_TOLERANCE_S;
      // at the same rate a small offset never goes away by itself (e.g. after play starts): fix it once it has
      // lasted a second
      if (!sameRate || Math.abs(behind) <= SETTLED_S) this.offSince = 0;
      else if (!this.offSince) this.offSince = now;
      const persistent = this.offSince > 0 && now - this.offSince > 1000;
      if ((Math.abs(behind) > tolerance || persistent) && now - this.lastSeek > 1500) {
        this.offSince = 0;
        // when the rates differ, restart the video on the far side of the window so it drifts across all of
        // it before the next jump: 2 x tolerance between jumps instead of 1 x
        this.intendedBehind = Math.abs(slip) < 1e-3 ? 0 : Math.sign(slip) * tolerance * 0.8;
        p.seekTo(target - this.intendedBehind + this.seekLead * rate, true);
        this.lastSeek = now;
        this.measureAfterSeek = true;
      }
    } else {
      if (state === 1 || state === 3) p.pauseVideo();
      // seeking an unstarted or cued video would start it; leave the poster frame until playback begins
      if (
        (state === 2 || state === 1 || state === 3) &&
        Math.abs(vt - target) > 0.1 &&
        now - this.lastSeek > 200
      ) {
        p.seekTo(target, true);
        this.lastSeek = now;
      }
    }
  }
}
