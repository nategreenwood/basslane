"""Bass stem separation with Demucs (the bass specialist of the fine-tuned HT-Demucs bag)."""
from __future__ import annotations

import os
import random
import threading
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
import soundfile as sf

SEPARATION_SEED = 0

_lock = threading.Lock()
_model = None
SAMPLE_RATE = 44100


def _device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def _bass_model():
    """Load htdemucs_ft once and keep only its bass-specialised sub-model (a quarter of the work)."""
    global _model
    if _model is None:
        from demucs.apply import BagOfModels
        from demucs.pretrained import get_model

        bag = get_model("htdemucs_ft")
        if isinstance(bag, BagOfModels):
            bass_idx = bag.sources.index("bass")
            best = int(np.argmax([float(w[bass_idx]) for w in bag.weights]))
            model = bag.models[best]
        else:
            model = bag
        model.eval()
        _model = model
    return _model


def separate_bass(mix_wav: Path, bass_out: Path, backing_out: Path, on_progress=None) -> str:
    """Write the bass stem and the mix with the bass removed. Returns the device used."""
    import torch
    from demucs.apply import apply_model

    audio, sr = sf.read(str(mix_wav), dtype="float32", always_2d=True)
    if sr != SAMPLE_RATE:
        raise ValueError(f"expected {SAMPLE_RATE} Hz audio, got {sr}")
    mix = torch.from_numpy(audio.T.copy())  # (channels, samples)

    ref = mix.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    device = _device()
    length = mix.shape[-1]

    def callback(d: dict) -> None:
        if on_progress and d.get("state") == "end":
            on_progress(min(1.0, d.get("segment_offset", 0) / max(1, length)))

    with _lock, torch.no_grad():
        model = _bass_model()
        # shifts=1 offsets the audio by a random amount (Demucs draws it from Python's `random`), so
        # without a fixed seed every Retry made a slightly different stem and moved an imported tab's
        # fit by several points (Schism: 55% -> 48%). Same song in, same stem out.
        random.seed(SEPARATION_SEED)
        out = apply_model(
            model, ((mix - mean) / std)[None], device=device, shifts=1, split=True, overlap=0.25,
            progress=False, callback=callback,
        )[0]
    bass = out[model.sources.index("bass")] * std + mean
    bass = bass.cpu().numpy()
    backing = audio.T - bass

    sf.write(str(bass_out), np.clip(bass.T, -1, 1), SAMPLE_RATE, subtype="PCM_16")
    sf.write(str(backing_out), np.clip(backing.T, -1, 1), SAMPLE_RATE, subtype="PCM_16")
    if device == "cuda":
        torch.cuda.empty_cache()
    return device
