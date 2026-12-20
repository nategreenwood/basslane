// Live bass input (e.g. a Rocksmith Real Tone cable, which is a USB microphone to Windows):
// capture, optional monitoring, and YIN pitch detection tuned for the bass range.

const MIN_HZ = 29; // a 5-string's low B is 31 Hz; YIN takes the first dip, so this doesn't pull notes down
const MAX_HZ = 420;
const GATE_DB = -50; // ignore anything quieter (string noise, hum)

export interface Detection {
  level: number; // dB
  freq: number;
  midi: number | null;
  cents: number;
  /** midi held for 2+ frames, else null */
  stable: number | null;
}

interface Stability {
  midi: number | null;
  count: number;
}

/** YIN pitch estimate in Hz, or 0 when nothing periodic is found. */
export function yin(buf: Float32Array, sr: number, threshold = 0.15): number {
  const maxTau = Math.min(Math.floor(sr / MIN_HZ), Math.floor(buf.length / 2));
  const minTau = Math.max(2, Math.floor(sr / MAX_HZ));
  const W = buf.length - maxTau;
  const d = new Float32Array(maxTau + 1);
  for (let tau = 1; tau <= maxTau; tau++) {
    let sum = 0;
    for (let i = 0; i < W; i++) {
      const x = buf[i] - buf[i + tau];
      sum += x * x;
    }
    d[tau] = sum;
  }
  // cumulative mean normalised difference
  const cmnd = new Float32Array(maxTau + 1);
  cmnd[0] = 1;
  let running = 0;
  for (let tau = 1; tau <= maxTau; tau++) {
    running += d[tau];
    cmnd[tau] = running > 0 ? (d[tau] * tau) / running : 1;
  }
  let tau = -1;
  for (let t = minTau; t < maxTau; t++) {
    if (cmnd[t] < threshold) {
      while (t + 1 < maxTau && cmnd[t + 1] < cmnd[t]) t++;
      tau = t;
      break;
    }
  }
  if (tau < 0) return 0;
  // parabolic interpolation around the minimum
  const a = cmnd[tau - 1],
    b = cmnd[tau],
    c = cmnd[tau + 1];
  const denom = a - 2 * b + c;
  const shift = denom !== 0 ? (0.5 * (a - c)) / denom : 0;
  return sr / (tau + (Math.abs(shift) < 1 ? shift : 0));
}

/** Pitch-analyse one buffer; `last` carries the frame-to-frame stability state. */
export function analyse(
  buf: Float32Array,
  sr: number,
  last: Stability = { midi: null, count: 0 },
): Detection {
  let sq = 0;
  for (let i = 0; i < buf.length; i++) sq += buf[i] * buf[i];
  const level = 10 * Math.log10(sq / buf.length + 1e-12);
  const freq = level > GATE_DB ? yin(buf, sr) : 0;
  if (!freq) {
    last.midi = null;
    last.count = 0;
    return { level, freq: 0, midi: null, cents: 0, stable: null };
  }
  const m = 69 + 12 * Math.log2(freq / 440);
  const midi = Math.round(m);
  if (midi === last.midi) last.count++;
  else {
    last.midi = midi;
    last.count = 1;
  }
  return {
    level,
    freq,
    midi,
    cents: Math.round((m - midi) * 100),
    stable: last.count >= 2 ? midi : null,
  };
}

export class BassInput {
  private ctx: AudioContext | null = null;
  stream: MediaStream | null = null;
  private analyser: AnalyserNode | null = null;
  private monitorGain: GainNode | null = null;
  private buf: Float32Array<ArrayBuffer> | null = null;
  private last: Stability = { midi: null, count: 0 };

  get active(): boolean {
    return !!this.stream;
  }

  static async devices(): Promise<MediaDeviceInfo[]> {
    const all = await navigator.mediaDevices.enumerateDevices();
    return all.filter((d) => d.kind === 'audioinput');
  }

  async start(deviceId?: string): Promise<void> {
    this.stop();
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: deviceId ? { exact: deviceId } : undefined,
        // raw signal: voice processing would wreck pitch detection
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
        channelCount: 1,
      },
    });
    this.ctx = new AudioContext({ latencyHint: 'interactive' });
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 4096; // ~85-93 ms: several periods of a low E
    src.connect(this.analyser);
    this.monitorGain = this.ctx.createGain();
    this.monitorGain.gain.value = 0;
    src.connect(this.monitorGain).connect(this.ctx.destination);
    this.buf = new Float32Array(this.analyser.fftSize);
  }

  stop(): void {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close();
    this.stream = this.ctx = this.analyser = this.monitorGain = null;
  }

  setMonitor(on: boolean): void {
    if (this.monitorGain) this.monitorGain.gain.value = on ? 1 : 0;
  }

  /** Seconds between plucking and the detector "seeing" the note (half the window + device latency). */
  lag(): number {
    if (!this.ctx || !this.analyser) return 0;
    return this.analyser.fftSize / 2 / this.ctx.sampleRate + (this.ctx.baseLatency || 0);
  }

  /** Current reading. Only call while active. */
  read(): Detection {
    this.analyser!.getFloatTimeDomainData(this.buf!);
    return analyse(this.buf!, this.ctx!.sampleRate, this.last);
  }
}
