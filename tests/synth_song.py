"""Make a synthetic song (plucked bass + drums + chord pad) with a known bass line, for accuracy tests."""
from __future__ import annotations

import numpy as np

SR = 44100


def pluck(freq: float, dur: float, sr: int = SR, rng=None) -> np.ndarray:
    t = np.arange(int(dur * sr)) / sr
    sig = sum((0.9 ** k) / k * np.sin(2 * np.pi * freq * k * t + (rng.uniform(0, 6.28) if rng is not None else 0)) for k in range(1, 7))
    env = np.exp(-t * 2.5) * np.minimum(1, t / 0.004)
    release = np.minimum(1, (dur - t) / 0.02).clip(0, 1)
    return sig * env * release


def bass_line(bpm: float = 100, bars: int = 16, seed: int = 1) -> list[dict]:
    """Eighth/quarter-note riff in E minor across all four strings."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    riffs = [
        [(28, 1), (28, .5), (31, .5), (33, 1), (35, .5), (38, .5)],
        [(40, .5), (40, .5), (38, .5), (35, .5), (33, 1), (31, 1)],
        [(45, .5), (43, .5), (40, 1), (47, .5), (45, .5), (43, 1)],
        [(36, 1), (36, .5), (38, .5), (40, .5), (43, .5), (52, 1)],
    ]
    notes, t = [], 2 * beat  # two beats of silence
    for bar in range(bars):
        for midi, beats in riffs[bar % len(riffs)]:
            dur = beats * beat
            notes.append({"t": t, "d": dur * rng.uniform(0.75, 0.92), "midi": midi})
            t += dur
    return notes


def legato_line(bpm: float = 100, bars: int = 8, seed: int = 3) -> list[dict]:
    """A riff full of the things plucks don't mark: hammer-ons, pull-offs, slides, fast runs and fast
    repeated notes. Each note has a "kind"; hammer/pull/slide notes aren't plucked (the string keeps
    ringing from the note before)."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    P, H, L, S = "pluck", "hammer", "pull", "slide"
    riffs = [
        [(28, 1, P), (31, .25, P), (33, .25, H), (31, .25, L), (28, .25, L), (33, .5, P), (35, .5, H), (33, 1, L)],
        [(33, .25, P), (35, .25, P), (36, .25, P), (38, .25, P), (40, .5, P), (43, .5, S), (40, 1, S), (38, 1, P)],
        [(28, .25, P), (28, .25, P), (28, .25, P), (28, .25, P), (38, .5, P), (40, .5, H), (38, .5, L), (36, .5, P),
         (35, 1, P)],
        [(45, .5, P), (47, .25, H), (45, .25, L), (43, 1, S), (40, .5, P), (41, .25, H), (40, .25, L), (38, 1, P)],
    ]
    notes, t = [], 2 * beat
    for bar in range(bars):
        riff = riffs[bar % len(riffs)]
        for i, (midi, beats, kind) in enumerate(riff):
            dur = beats * beat
            nxt = riff[i + 1][2] if i + 1 < len(riff) else P
            # a note that runs into a hammer-on/pull-off/slide rings right up to it
            held = dur if nxt != P else dur * rng.uniform(0.75, 0.92)
            notes.append({"t": t, "d": held, "midi": midi, "kind": kind})
            t += dur
    return notes


def _phrase(notes: list[dict], rng) -> np.ndarray:
    """One pluck ringing through legato notes: a single oscillator whose pitch steps (hammer/pull)
    or glides (slide) between notes, with a softer bump in level at each fretting-hand note."""
    t0, end = notes[0]["t"], notes[-1]["t"] + notes[-1]["d"]
    n = int((end - t0) * SR)
    t = np.arange(n) / SR
    midi = np.zeros(n)
    bump = np.ones(n)
    for k, nt in enumerate(notes):
        i = int((nt["t"] - t0) * SR)
        midi[i:] = nt["midi"]
        if k:
            if nt["kind"] == "slide":
                g = min(n - i, int(0.06 * SR))
                midi[i:i + g] = np.linspace(notes[k - 1]["midi"], nt["midi"], g)
            bump[i:] *= 1 + 0.5 * np.exp(-(t[i:] - t[i]) * 25)   # hammer-ons are quieter than plucks
    phase = np.cumsum(2 * np.pi * 440 * 2 ** ((midi - 69) / 12) / SR)
    sig = sum((0.9 ** k) / k * np.sin(k * phase + rng.uniform(0, 6.28)) for k in range(1, 7))
    env = np.exp(-t * 2.0) * np.minimum(1, t / 0.004) * bump
    release = np.minimum(1, (end - t0 - t) / 0.02).clip(0, 1)
    return sig * env * release


def render(notes: list[dict], bpm: float = 100, with_band: bool = True, seed: int = 2,
           detune_cents: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Returns (mix stereo (2, n), bass mono (n,))."""
    rng = np.random.default_rng(seed)
    end = max(n["t"] + n["d"] for n in notes) + 1.0
    n_samples = int(end * SR)
    bass = np.zeros(n_samples)
    phrases: list[list[dict]] = []
    for n in notes:
        if n.get("kind", "pluck") != "pluck" and phrases:
            phrases[-1].append(n)
        else:
            phrases.append([n])
    for ph in phrases:
        if len(ph) == 1:
            n = ph[0]
            s = pluck(440 * 2 ** ((n["midi"] + detune_cents / 100 - 69) / 12), n["d"], rng=rng)
        else:
            s = _phrase([{**n, "midi": n["midi"] + detune_cents / 100} for n in ph], rng)
        i = int(ph[0]["t"] * SR)
        bass[i:i + len(s)] += s[: n_samples - i]
    bass *= 0.35 / (np.max(np.abs(bass)) + 1e-9)

    band = np.zeros(n_samples)
    if with_band:
        beat = 60 / bpm
        tt = np.arange(int(0.25 * SR)) / SR
        kick = np.sin(2 * np.pi * (50 + 90 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 14)
        snare = rng.normal(0, 1, len(tt)) * np.exp(-tt * 22)
        hat = np.diff(rng.normal(0, 1, len(tt) + 1)) * np.exp(-tt * 60)
        for k in range(int(end / (beat / 2))):
            i = int(k * beat / 2 * SR)
            seg = slice(i, min(n_samples, i + len(tt)))
            m = seg.stop - seg.start
            band[seg] += 0.15 * hat[:m]
            if k % 2 == 0:
                band[seg] += (0.8 if (k // 2) % 2 == 0 else 0) * kick[:m] + (0.45 if (k // 2) % 2 == 1 else 0) * snare[:m]
        # chord pad (E minor / C / G / D), well above the bass register
        chords = [[64, 67, 71], [60, 64, 67], [67, 71, 74], [62, 66, 69]]
        bar = 4 * beat
        t = np.arange(n_samples) / SR
        for b in range(int(end / bar) + 1):
            seg = slice(int(b * bar * SR), min(n_samples, int((b + 1) * bar * SR)))
            for m in chords[b % 4]:
                f = 440 * 2 ** ((m - 69) / 12)
                band[seg] += 0.05 * np.sign(np.sin(2 * np.pi * f * t[seg])) * 0.5 + 0.05 * np.sin(2 * np.pi * f * 2 * t[seg])
    mix = bass + band
    mix /= max(1.0, np.max(np.abs(mix)) / 0.95)
    stereo = np.stack([mix, mix * 0.98])
    return stereo, bass
