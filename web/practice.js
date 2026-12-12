// Practice view: scrolling tab, fretboard with upcoming notes, timeline with looping, live scoring.
import { BassInput } from "./input.js";

const EARLY_S = 0.12; // a note counts if you play it this early...
const LATE_S = 0.25;  // ...or this late (longer notes allow up to 0.4 s)
// lowest string first; 4-string basses use E A D G = entries 1-4, 5/6-string add low B / high C
const STRING_COLORS = ["#fb923c", "#38bdf8", "#a3e635", "#f472b6", "#c084fc", "#facc15"];
const NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const MAX_FRET = 20;
const INLAYS = [3, 5, 7, 9, 15, 17, 19];

const $ = (id) => document.getElementById(id);
const noteName = (m) => NOTE_NAMES[m % 12] + (Math.floor(m / 12) - 1);
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function rgba(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, Math.min(r, h / 2, w / 2));
}

/** index of the first element with key(el) >= value */
function lowerBound(arr, value, key = (x) => x) {
  let lo = 0, hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (key(arr[mid]) < value) lo = mid + 1; else hi = mid;
  }
  return lo;
}

export class Practice {
  constructor() {
    this.audio = $("audio");
    this.tabCanvas = $("tabCanvas");
    this.fretCanvas = $("fretCanvas");
    this.timeline = $("timeline");
    this.songId = null;
    this.chart = null;
    this.loop = { a: null, b: null, on: false };
    this.smooth = 0;
    this.lastPerf = performance.now();
    this.raf = null;
    this.timelineCache = null;
    this.drag = null;
    this.input = new BassInput();
    this.detected = null;
    this.results = new Map(); // note index -> "hit" | "miss"
    this.judgeFrom = 0;
    this.stats = { hit: 0, miss: 0, streak: 0, best: 0 };
    this.bindControls();
    this.bindInput();
    new ResizeObserver(() => this.resize()).observe($("practiceView"));
  }

  // ---------- lifecycle ----------
  async open(id) {
    if (this.songId !== id || !this.chart) {
      const meta = await fetch(`/api/songs/${id}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error("not found"))));
      if (meta.status !== "done") throw new Error("this song hasn't finished processing yet");
      const chart = await fetch(`/media/${id}/chart.json`).then((r) => r.json());
      chart.notes.sort((a, b) => a.t - b.t);
      this.chart = chart;
      this.songId = id;
      this.loop = { a: null, b: null, on: false };
      this.updateLoopButtons();
      $("songTitle").textContent = chart.title || meta.title;
      $("songSub").textContent = [chart.artist, chart.source === "tab" ? `from tab${chart.tabTrack ? ` (${chart.tabTrack})` : ""}` : "auto chart",
        `${Math.round(chart.tempo)} BPM`, `${chart.notes.length} notes`, `${(chart.tuning.name || "Standard").toLowerCase()} tuning ${chart.tuning.names.join(" ")}`]
        .filter(Boolean).join(" · ");
      this.setSource($("audioSel").value, 0);
    }
    $("songHeader").hidden = false;
    this.resize();
    if (!this.raf) this.raf = requestAnimationFrame(() => this.frame());
  }

  close() {
    this.audio.pause();
    cancelAnimationFrame(this.raf);
    this.raf = null;
  }

  setSource(kind, at = this.audio.currentTime) {
    const a = this.audio;
    const wasPlaying = !a.paused;
    a.pause();
    a.src = `/media/${this.songId}/${this.chart.audio[kind]}`;
    a.preservesPitch = true;
    const rate = parseFloat($("speedSel").value);
    a.defaultPlaybackRate = rate;
    a.playbackRate = rate;
    a.volume = parseFloat($("volume").value);
    a.addEventListener("loadedmetadata", () => {
      a.currentTime = at || 0;
      if (wasPlaying) a.play();
    }, { once: true });
  }

  // ---------- controls ----------
  bindControls() {
    const a = this.audio;
    $("playBtn").onclick = () => this.togglePlay();
    $("backBtn").onclick = () => this.seek(a.currentTime - 5);
    $("fwdBtn").onclick = () => this.seek(a.currentTime + 5);
    $("speedSel").onchange = (e) => { a.defaultPlaybackRate = a.playbackRate = parseFloat(e.target.value); };
    $("audioSel").onchange = (e) => this.chart && this.setSource(e.target.value);
    $("volume").oninput = (e) => { a.volume = parseFloat(e.target.value); };
    $("offset").oninput = (e) => { $("offsetVal").textContent = `${e.target.value} ms`; };
    $("loopA").onclick = () => this.setLoopPoint("a");
    $("loopB").onclick = () => this.setLoopPoint("b");
    $("loopToggle").onclick = () => { this.loop.on = !this.loop.on && this.loop.a != null && this.loop.b != null; this.updateLoopButtons(); };
    a.addEventListener("play", () => ($("playBtn").textContent = "❚❚"));
    a.addEventListener("pause", () => ($("playBtn").textContent = "▶"));

    document.addEventListener("keydown", (e) => {
      if ($("practiceView").hidden || !this.chart) return;
      if (e.target.matches("input, select, textarea") && e.target.type !== "range") return;
      const k = e.key;
      if (k === " ") { e.preventDefault(); this.togglePlay(); }
      else if (k === "ArrowLeft") { e.preventDefault(); this.seek(a.currentTime - 5); }
      else if (k === "ArrowRight") { e.preventDefault(); this.seek(a.currentTime + 5); }
      else if (k === "[") this.setLoopPoint("a");
      else if (k === "]") this.setLoopPoint("b");
      else if (k === "l" || k === "L") $("loopToggle").click();
    });

    const tl = this.timeline;
    const timeAt = (e) => {
      const r = tl.getBoundingClientRect();
      return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (this.chart?.duration || 0);
    };
    tl.addEventListener("pointerdown", (e) => {
      if (!this.chart) return;
      tl.setPointerCapture(e.pointerId);
      if (e.shiftKey) {
        const t = timeAt(e);
        this.drag = { from: t };
        this.loop = { a: t, b: t, on: false };
      } else {
        this.drag = { seek: true };
        this.seek(timeAt(e));
      }
    });
    tl.addEventListener("pointermove", (e) => {
      if (!this.drag) return;
      const t = timeAt(e);
      if (this.drag.seek) this.seek(t);
      else { this.loop.a = Math.min(this.drag.from, t); this.loop.b = Math.max(this.drag.from, t); }
    });
    tl.addEventListener("pointerup", () => {
      if (this.drag && !this.drag.seek && this.loop.b - this.loop.a > 0.3) {
        this.loop.on = true;
        this.seek(this.loop.a);
      }
      this.drag = null;
      this.updateLoopButtons();
    });
  }

  togglePlay() {
    const a = this.audio;
    if (a.paused) a.play(); else a.pause();
  }

  seek(t) {
    const d = this.chart?.duration || this.audio.duration || 0;
    this.audio.currentTime = Math.max(0, Math.min(d, t));
    this.smooth = this.audio.currentTime;
    this.resetJudging(this.audio.currentTime);
  }

  // ---------- bass input & scoring ----------
  bindInput() {
    const sel = $("inputSel");
    $("connectBtn").onclick = async () => {
      if (this.input.active) {
        this.input.stop();
        $("connectBtn").textContent = "Connect bass";
        $("connectBtn").classList.remove("on");
        $("tuner").textContent = "";
        $("meterFill").style.width = "0";
        return;
      }
      try {
        await this.input.start(sel.value || undefined);
        localStorage.setItem("basslane.input", sel.value);
        this.input.setMonitor($("monitorChk").checked);
        $("connectBtn").textContent = "Disconnect";
        $("connectBtn").classList.add("on");
        $("resetScore").hidden = false;
        await this.fillDevices(); // labels only appear once permission is granted
      } catch (e) {
        alert(`Couldn't open the bass input: ${e.message}`);
      }
    };
    $("monitorChk").onchange = (e) => this.input.setMonitor(e.target.checked);
    $("resetScore").onclick = () => {
      this.stats = { hit: 0, miss: 0, streak: 0, best: 0 };
      this.resetJudging(0, true);
    };
    navigator.mediaDevices?.addEventListener?.("devicechange", () => this.fillDevices());
    this.fillDevices();
  }

  async fillDevices() {
    const sel = $("inputSel");
    let devices = [];
    try { devices = await BassInput.devices(); } catch { return; }
    const saved = localStorage.getItem("basslane.input");
    const current = this.input.active ? this.input.stream.getAudioTracks()[0]?.getSettings().deviceId : sel.value || saved;
    sel.replaceChildren(new Option("Default input", ""));
    devices.forEach((d, i) => sel.add(new Option(d.label || `Input ${i + 1}`, d.deviceId)));
    const cable = devices.find((d) => /rocksmith|real ?tone|guitar/i.test(d.label));
    if (current && devices.some((d) => d.deviceId === current)) sel.value = current;
    else if (cable) sel.value = cable.deviceId;
  }

  resetJudging(from, all = false) {
    this.judgeFrom = from;
    for (const [i] of this.results) {
      if (all || this.chart?.notes[i].t >= from - 0.5) this.results.delete(i);
    }
  }

  /** Mark notes hit while the detected pitch matches inside the timing window; missed once it passes. */
  judge(t, det) {
    const notes = this.chart.notes;
    const s = this.stats;
    for (let i = lowerBound(notes, t - 2, (n) => n.t); i < notes.length && notes[i].t - EARLY_S <= t; i++) {
      const n = notes[i];
      if (n.t < this.judgeFrom || this.results.has(i)) continue;
      const end = n.t + Math.max(LATE_S, Math.min(n.d, 0.4));
      // octave slips are a detector artefact on bass, not a player mistake
      const match = det.stable != null && (det.stable === n.midi || Math.abs(det.stable - n.midi) === 12);
      if (match) {
        this.results.set(i, "hit");
        s.hit++; s.streak++; s.best = Math.max(s.best, s.streak);
      } else if (t > end) {
        this.results.set(i, "miss");
        s.miss++; s.streak = 0;
      }
    }
  }

  updateInputUI(det) {
    $("meterFill").style.width = `${Math.max(0, Math.min(100, ((det.level + 60) / 60) * 100))}%`;
    const tuner = $("tuner");
    if (det.midi != null) {
      const ok = Math.abs(det.cents) <= 10;
      tuner.innerHTML = `${noteName(det.midi)} <span class="${ok ? "in" : "off"}">${det.cents >= 0 ? "+" : ""}${det.cents}¢</span>`;
    } else if (tuner.textContent) {
      tuner.textContent = "";
    }
    const { hit, miss, streak, best } = this.stats;
    const total = hit + miss;
    $("score").innerHTML = total
      ? `Hit <b>${hit}</b>/${total} (${Math.round((hit / total) * 100)}%) · streak <b>${streak}</b> · best ${best}`
      : "Play along — notes turn green when you hit them";
  }

  setLoopPoint(which) {
    this.loop[which] = this.audio.currentTime;
    if (this.loop.a != null && this.loop.b != null && this.loop.b < this.loop.a) [this.loop.a, this.loop.b] = [this.loop.b, this.loop.a];
    if (this.loop.a != null && this.loop.b != null && this.loop.b - this.loop.a > 0.3) this.loop.on = true;
    this.updateLoopButtons();
  }

  updateLoopButtons() {
    $("loopA").classList.toggle("on", this.loop.a != null);
    $("loopB").classList.toggle("on", this.loop.b != null);
    $("loopToggle").classList.toggle("on", this.loop.on);
  }

  // ---------- timing ----------
  /** audio.currentTime only updates every few frames; keep a smooth clock that tracks it. */
  audioTime() {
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

  // ---------- drawing ----------
  resize() {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [this.tabCanvas, this.fretCanvas, this.timeline]) {
      const w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
      if (w && (c.width !== w || c.height !== h)) { c.width = w; c.height = h; }
    }
    this.timelineCache = null;
  }

  frame() {
    this.raf = requestAnimationFrame(() => this.frame());
    if (!this.chart || $("practiceView").hidden) return;
    const at = this.audioTime();
    if (this.loop.on && this.loop.b > this.loop.a && at >= this.loop.b) this.seek(this.loop.a);
    const t = at - parseFloat($("offset").value) / 1000;
    if (this.input.active) {
      this.detected = this.input.read();
      if (!this.audio.paused) this.judge(t - this.input.lag(), this.detected);
      this.updateInputUI(this.detected);
    } else {
      this.detected = null;
    }
    this.drawTab(t);
    this.drawFretboard(t);
    this.drawTimeline(at);
    this.drawInfo(t, at);
  }

  ctx(canvas) {
    const dpr = window.devicePixelRatio || 1;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight);
    return [ctx, canvas.clientWidth, canvas.clientHeight];
  }

  get nStr() {
    return this.chart?.tuning?.midi?.length || 4;
  }

  /** colour of string s (0 = lowest); a 4-string keeps the same colours as the low strings of a 5/6 */
  color(s) {
    const offset = this.nStr >= 5 ? 0 : 1;
    return STRING_COLORS[Math.min(STRING_COLORS.length - 1, s + offset)];
  }

  barInfo(beatIndex) {
    // charts from an imported tab carry the tab's own bar and beat numbers (time signatures, repeats)
    const { beatBar, beatNum } = this.chart;
    if (beatBar && beatIndex >= 0 && beatIndex < beatBar.length) return { bar: beatBar[beatIndex], beat: beatNum[beatIndex] };
    const rel = beatIndex - this.chart.downbeatPhase;
    const per = this.chart.beatsPerBar || 4;
    return { bar: Math.floor(rel / per) + 1, beat: ((rel % per) + per) % per + 1 };
  }

  drawTab(t) {
    const [ctx, W, H] = this.ctx(this.tabCanvas);
    const { notes, beats } = this.chart;
    const pps = parseFloat($("zoom").value);
    const labelW = 34, top = 30, bottom = 14;
    const gap = (H - top - bottom) / this.nStr;
    const yOf = (s) => top + (this.nStr - 1 - s) * gap + gap / 2;
    const nowX = labelW + (W - labelW) * 0.2;
    const xOf = (time) => nowX + (time - t) * pps;
    const t0 = t - (nowX - labelW) / pps, t1 = t + (W - nowX) / pps;

    // loop region
    if (this.loop.a != null && this.loop.b != null && this.loop.b > this.loop.a) {
      ctx.fillStyle = this.loop.on ? "rgba(45,212,191,.08)" : "rgba(255,255,255,.04)";
      ctx.fillRect(Math.max(labelW, xOf(this.loop.a)), top - 6, xOf(this.loop.b) - Math.max(labelW, xOf(this.loop.a)), H - top - bottom + 12);
    }

    // beat and bar lines
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.textAlign = "left";
    for (let i = Math.max(0, lowerBound(beats, t0) - 1); i < beats.length && beats[i] <= t1; i++) {
      const x = xOf(beats[i]);
      if (x < labelW) continue;
      const { bar, beat } = this.barInfo(i);
      const isBar = beat === 1;
      ctx.strokeStyle = isBar ? "rgba(255,255,255,.22)" : "rgba(255,255,255,.07)";
      ctx.lineWidth = isBar ? 1.5 : 1;
      ctx.beginPath(); ctx.moveTo(x, top - 4); ctx.lineTo(x, H - bottom + 4); ctx.stroke();
      if (isBar && bar > 0) { ctx.fillStyle = "#6b7480"; ctx.fillText(String(bar), x + 4, top - 12); }
    }

    // strings
    for (let s = 0; s < this.nStr; s++) {
      const y = yOf(s);
      ctx.strokeStyle = rgba(this.color(s), 0.35);
      ctx.lineWidth = 1 + (this.nStr - 1 - s) * 0.5;
      ctx.beginPath(); ctx.moveTo(labelW, y); ctx.lineTo(W, y); ctx.stroke();
      ctx.fillStyle = this.color(s);
      ctx.font = "600 14px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(this.chart.tuning.names[s], labelW / 2, y + 5);
    }

    // notes
    const showNames = $("showNames").checked;
    const headW = 30, headH = Math.min(26, gap * 0.8);
    let i = lowerBound(notes, t0 - 4, (n) => n.t);
    for (; i < notes.length && notes[i].t <= t1; i++) {
      const n = notes[i];
      if (n.t + n.d < t0) continue;
      const x = xOf(n.t), y = yOf(n.string), w = Math.max(headW, n.d * pps);
      const col = this.color(n.string);
      const active = n.t <= t && t < n.t + n.d;
      const past = n.t + n.d <= t;
      const result = this.results.get(i);
      ctx.globalAlpha = result === "hit" ? 0.85 : past ? 0.3 : 1;
      // sustain tail
      if (w > headW) {
        ctx.fillStyle = rgba(col, 0.35);
        roundRect(ctx, x + headW / 2, y - 4, w - headW / 2, 8, 4); ctx.fill();
      }
      if (active) { ctx.shadowColor = col; ctx.shadowBlur = 18; }
      ctx.fillStyle = col;
      roundRect(ctx, x, y - headH / 2, headW, headH, 7); ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "#0b0e12";
      ctx.font = "700 14px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(n.fret), x + headW / 2, y + 5);
      if (result) {
        ctx.strokeStyle = result === "hit" ? "#4ade80" : "#f87171";
        ctx.lineWidth = 3;
        roundRect(ctx, x - 2, y - headH / 2 - 2, headW + 4, headH + 4, 8); ctx.stroke();
      }
      if (showNames) {
        ctx.fillStyle = "#cbd5e1";
        ctx.font = "11px Segoe UI, sans-serif";
        ctx.fillText(noteName(n.midi), x + headW / 2, y + headH / 2 + 12);
      }
      ctx.globalAlpha = 1;
    }

    // now line
    const grad = ctx.createLinearGradient(nowX - 30, 0, nowX, 0);
    grad.addColorStop(0, "rgba(45,212,191,0)");
    grad.addColorStop(1, "rgba(45,212,191,.12)");
    ctx.fillStyle = grad;
    ctx.fillRect(nowX - 30, top - 6, 30, H - top - bottom + 12);
    ctx.strokeStyle = "#2dd4bf";
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(nowX, top - 8); ctx.lineTo(nowX, H - bottom + 8); ctx.stroke();
  }

  fretGeometry(W, H) {
    const nutX = 78, endX = W - 18;
    const span = 1 - Math.pow(2, -(MAX_FRET + 0.5) / 12);
    const wire = (f) => nutX + ((1 - Math.pow(2, -f / 12)) / span) * (endX - nutX);
    const top = 18, boardH = H - top - 30;
    const yOf = (s) => top + boardH * (0.13 + (this.nStr - 1 - s) * (0.74 / Math.max(1, this.nStr - 1)));
    const xOfFret = (f) => (f === 0 ? nutX / 2 + 12 : (wire(f - 1) + wire(f)) / 2);
    return { nutX, endX, wire, top, boardH, yOf, xOfFret };
  }

  drawFretboard(t) {
    const [ctx, W, H] = this.ctx(this.fretCanvas);
    const g = this.fretGeometry(W, H);
    const { notes } = this.chart;

    // board
    ctx.fillStyle = "#1b1f26";
    ctx.fillRect(g.nutX, g.top, g.wire(MAX_FRET) - g.nutX + 6, g.boardH);
    // inlays
    ctx.fillStyle = "#2c333d";
    const midY = g.top + g.boardH / 2;
    for (const f of INLAYS) { ctx.beginPath(); ctx.arc(g.xOfFret(f), midY, 6, 0, Math.PI * 2); ctx.fill(); }
    for (const dy of [-g.boardH * 0.25, g.boardH * 0.25]) { ctx.beginPath(); ctx.arc(g.xOfFret(12), midY + dy, 6, 0, Math.PI * 2); ctx.fill(); }
    // frets + numbers
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    for (let f = 0; f <= MAX_FRET; f++) {
      const x = g.wire(f);
      ctx.strokeStyle = f === 0 ? "#d1d5db" : "#4b5563";
      ctx.lineWidth = f === 0 ? 5 : 2;
      ctx.beginPath(); ctx.moveTo(x, g.top); ctx.lineTo(x, g.top + g.boardH); ctx.stroke();
      if (f > 0 && (INLAYS.includes(f) || f === 12 || f === 1)) {
        ctx.fillStyle = "#6b7480";
        ctx.fillText(String(f), g.xOfFret(f), g.top + g.boardH + 18);
      }
    }
    ctx.fillStyle = "#6b7480";
    ctx.fillText("open", g.xOfFret(0), g.top + g.boardH + 18);

    // which notes matter now
    let i = lowerBound(notes, t - 4, (n) => n.t);
    let current = null;
    const upcoming = [];
    for (; i < notes.length && notes[i].t < t + 4; i++) {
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
      ctx.beginPath(); ctx.moveTo(26, y); ctx.lineTo(g.wire(MAX_FRET) + 6, y); ctx.stroke();
      ctx.fillStyle = this.color(s);
      ctx.font = "600 13px Segoe UI, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(this.chart.tuning.names[s], 6, y + 4.5);
    }

    // upcoming: outlined markers, closer notes stronger; the next one has a closing ring
    const seen = new Set(current ? [`${current.string}:${current.fret}`] : []);
    upcoming.forEach((n, k) => {
      const key = `${n.string}:${n.fret}`;
      const x = g.xOfFret(n.fret), y = g.yOf(n.string), col = this.color(n.string);
      if (k === 0) {
        const lead = Math.min(1, (n.t - t) / 1.2);
        ctx.strokeStyle = rgba(col, 0.9 - lead * 0.5);
        ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.arc(x, y, 15 + lead * 38, 0, Math.PI * 2); ctx.stroke();
      }
      if (seen.has(key)) return;
      seen.add(key);
      const alpha = [0.95, 0.6, 0.4, 0.28][k];
      ctx.fillStyle = "#0f1216";
      ctx.beginPath(); ctx.arc(x, y, 14, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = rgba(col, alpha);
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fillStyle = rgba(col, alpha);
      ctx.font = "700 13px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(n.fret), x, y + 4.5);
    });

    if (current) {
      const x = g.xOfFret(current.fret), y = g.yOf(current.string), col = this.color(current.string);
      ctx.shadowColor = col; ctx.shadowBlur = 22;
      ctx.fillStyle = col;
      ctx.beginPath(); ctx.arc(x, y, 16, 0, Math.PI * 2); ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "#0b0e12";
      ctx.font = "700 14px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(current.fret), x, y + 5);
    }
    // where you're playing: the detected pitch, on the target note's string when it fits there
    const det = this.detected;
    if (det?.stable != null) {
      const opens = this.chart.tuning.midi;
      const target = current || upcoming[0];
      let pos = null;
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
        const x = g.xOfFret(pos[1]), y = g.yOf(pos[0]);
        const onTarget = target && det.stable === target.midi;
        ctx.strokeStyle = onTarget ? "#4ade80" : "#f8fafc";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(x, y - 21); ctx.lineTo(x + 21, y); ctx.lineTo(x, y + 21); ctx.lineTo(x - 21, y); ctx.closePath();
        ctx.stroke();
      }
    }

    this.current = current;
    this.next = upcoming[0] || null;
  }

  drawTimeline(at) {
    const [ctx, W, H] = this.ctx(this.timeline);
    const dur = this.chart.duration || 1;
    if (!this.timelineCache || this.timelineCache.width !== this.timeline.width) {
      // note density per string, drawn once
      const c = document.createElement("canvas");
      c.width = this.timeline.width; c.height = this.timeline.height;
      const cx = c.getContext("2d");
      const sx = c.width / dur, rowH = c.height / (this.nStr + 1);
      for (const n of this.chart.notes) {
        cx.fillStyle = rgba(this.color(n.string), 0.75);
        cx.fillRect(n.t * sx, rowH * (0.5 + (this.nStr - 1 - n.string)), Math.max(1, n.d * sx), rowH * 0.7);
      }
      this.timelineCache = c;
    }
    ctx.drawImage(this.timelineCache, 0, 0, W, H);
    if (this.loop.a != null && this.loop.b != null) {
      ctx.fillStyle = this.loop.on ? "rgba(45,212,191,.18)" : "rgba(255,255,255,.08)";
      ctx.fillRect((this.loop.a / dur) * W, 0, ((this.loop.b - this.loop.a) / dur) * W, H);
    }
    const x = (at / dur) * W;
    ctx.fillStyle = "#2dd4bf";
    ctx.fillRect(x - 1, 0, 2, H);
  }

  drawInfo(t, at) {
    $("clock").textContent = `${fmt(at)} / ${fmt(this.chart.duration)}`;
    const bi = lowerBound(this.chart.beats, t + 1e-6) - 1;
    const where = bi >= 0 ? (() => { const { bar, beat } = this.barInfo(bi); return bar > 0 ? `Bar ${bar}, beat ${beat}` : "Pickup"; })() : "Intro";
    const desc = (n) => `${noteName(n.midi)} — ${this.chart.tuning.names[n.string]} string, ${n.fret === 0 ? "open" : `fret ${n.fret}`}`;
    const parts = [where];
    if (this.current) parts.push(`Now: ${desc(this.current)}`);
    else if (this.next) parts.push(`Next: ${desc(this.next)}`);
    const text = parts.join(" · ");
    if ($("nowNote").textContent !== text) $("nowNote").textContent = text;
  }
}
