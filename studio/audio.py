"""Tiny procedural soundtrack synthesizer for Sonnet Studio.

Generates a short, original, style-matched music bed (pads, arpeggio, bass
and soft percussion) with NumPy only. No samples or external assets.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 44100

# Per-style synth presets. Chords are semitone offsets from the root note.
AUDIO_PRESETS = {
    "synthwave": {
        "bpm": 100, "root": 45, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7, 10], [8, 12, 15, 19], [3, 7, 10, 14], [10, 14, 17, 21]],
        "arp": 0.5, "arp_pattern": [0, 1, 2, 3, 2, 1, 2, 3], "arp_octave": 24,
        "pad": 0.42, "arp_gain": 0.32, "bright": 0.9, "decay": 0.22, "bass": 0.42,
        "kick": [0, 1, 2, 3], "hat": 0.18, "echo": 0.38, "pad_cut": 0.38,
    },
    "cosmic": {
        "bpm": 70, "root": 41, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7, 10, 14], [8, 12, 15, 19, 22], [5, 8, 12, 15, 19], [3, 7, 10, 14, 17]],
        "arp": 1.0, "arp_pattern": [0, 2, 1, 3, 2, 4, 3, 1], "arp_octave": 24,
        "pad": 0.62, "arp_gain": 0.22, "bright": 0.55, "decay": 0.5, "bass": 0.30,
        "kick": [], "hat": 0.0, "echo": 0.45, "pad_cut": 0.30,
    },
    "automotive": {
        "bpm": 124, "root": 43, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7, 10], [5, 8, 12, 15], [8, 12, 15, 19], [7, 10, 14, 17]],
        "arp": 0.25, "arp_pattern": [0, 2, 1, 3, 2, 3, 1, 2], "arp_octave": 24,
        "pad": 0.34, "arp_gain": 0.30, "bright": 0.85, "decay": 0.11, "bass": 0.50,
        "kick": [0, 1, 2, 3], "hat": 0.26, "echo": 0.26, "pad_cut": 0.30,
    },
    "noir": {
        "bpm": 76, "root": 38, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7, 10, 14], [8, 12, 15, 19, 22], [3, 7, 10, 14, 17], [10, 14, 17, 21, 24]],
        "arp": 1.0, "arp_pattern": [0, 2, 1, 3, 2, 4, 1, 2], "arp_octave": 12,
        "pad": 0.58, "arp_gain": 0.24, "bright": 0.4, "decay": 0.6, "bass": 0.48,
        "kick": [], "hat": 0.07, "echo": 0.42, "pad_cut": 0.32,
    },
    "nature": {
        "bpm": 72, "root": 48, "scale": [0, 2, 4, 7, 9, 12, 14],
        "chords": [[0, 7, 12, 16, 19], [9, 16, 21, 24, 28], [5, 12, 16, 19, 21], [7, 14, 19, 23, 26]],
        "arp": 0.5, "arp_pattern": [0, 2, 4, 3, 1, 3, 2, 4], "arp_octave": 24,
        "pad": 0.50, "arp_gain": 0.32, "bright": 0.6, "decay": 0.42, "bass": 0.26,
        "kick": [], "hat": 0.04, "echo": 0.44, "pad_cut": 0.34,
    },
    "tech": {
        "bpm": 116, "root": 45, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 7, 12, 15], [10, 14, 17, 22], [5, 12, 15, 19], [3, 10, 14, 19]],
        "arp": 0.25, "arp_pattern": [0, 1, 2, 1, 3, 2, 1, 2], "arp_octave": 24,
        "pad": 0.36, "arp_gain": 0.28, "bright": 0.95, "decay": 0.10, "bass": 0.46,
        "kick": [0, 1, 2, 3], "hat": 0.24, "echo": 0.24, "pad_cut": 0.28,
    },
    "minimal": {
        "bpm": 90, "root": 48, "scale": [0, 2, 4, 7, 9, 12],
        "chords": [[0, 7, 12, 16], [9, 16, 21, 24], [5, 12, 16, 21], [7, 14, 16, 23]],
        "arp": 0.5, "arp_pattern": [0, 2, 1, 3, 2, 1, 3, 2], "arp_octave": 24,
        "pad": 0.46, "arp_gain": 0.30, "bright": 0.65, "decay": 0.20, "bass": 0.32,
        "kick": [0, 2], "hat": 0.10, "echo": 0.34, "pad_cut": 0.34,
    },
    "daylight": {
        "bpm": 104, "root": 48, "scale": [0, 2, 4, 5, 7, 9, 11],
        "chords": [[0, 4, 7, 11], [9, 12, 16, 19], [5, 9, 12, 16], [7, 11, 14, 17]],
        "arp": 0.5, "arp_pattern": [0, 1, 2, 3, 2, 3, 1, 2], "arp_octave": 24,
        "pad": 0.44, "arp_gain": 0.32, "bright": 0.8, "decay": 0.20, "bass": 0.34,
        "kick": [0, 2], "hat": 0.16, "echo": 0.30, "pad_cut": 0.34,
    },
}


def midi_hz(note: float) -> float:
    return 440.0 * (2.0 ** ((note - 69.0) / 12.0))


def _add(buf: np.ndarray, start: int, signal: np.ndarray, gain: float = 1.0):
    if start >= len(buf):
        return
    if start < 0:
        signal = signal[-start:]
        start = 0
    end = min(len(buf), start + len(signal))
    if end > start:
        buf[start:end] += signal[: end - start] * gain


def _env_ar(n: int, attack: float, release: float) -> np.ndarray:
    """Linear attack / sustain / cosine release envelope over n samples."""
    a = max(1, int(attack * SR))
    r = max(1, int(release * SR))
    env = np.ones(n, dtype=np.float64)
    a = min(a, n)
    env[:a] = np.linspace(0.0, 1.0, a, endpoint=False)
    r = min(r, n)
    env[-r:] *= np.linspace(1.0, 0.0, r) ** 1.5
    return env


def _pad_note(freq: float, n: int, cutoff: float, detune: float = 0.0, bright: float = 0.6) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    f = freq * (2.0 ** (detune / 1200.0))
    sig = np.sin(2 * np.pi * f * t)
    sig += (0.28 * bright) * np.sin(2 * np.pi * 2 * f * t + 0.3)
    sig += (0.12 * bright) * np.sin(2 * np.pi * 3 * f * t + 1.1)
    sig += 0.05 * np.sin(2 * np.pi * 4 * f * t)
    # Slow movement.
    sig *= 0.9 + 0.1 * np.sin(2 * np.pi * 0.25 * t + cutoff)
    return sig


def _pluck(freq: float, n: int, decay: float, bright: float) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    sig = np.sin(2 * np.pi * freq * t)
    sig += (0.36 * bright) * np.sin(2 * np.pi * 2 * freq * t + 0.2)
    sig += (0.9 * bright * bright * 0.16) * np.sin(2 * np.pi * 3 * freq * t + 0.5)
    sig += 0.05 * bright * np.sin(2 * np.pi * 5 * freq * t)
    env = np.exp(-t / max(0.03, decay)) * np.minimum(1.0, t / 0.006)
    # tiny click-free tail
    tail = min(n, int(0.02 * SR))
    env[-tail:] *= np.linspace(1.0, 0.0, tail)
    return sig * env


def _bass_note(freq: float, n: int, decay: float = 0.0) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    sig = np.sin(2 * np.pi * freq * t) + 0.16 * np.sin(2 * np.pi * 2 * freq * t) + 0.06 * np.sin(2 * np.pi * 3 * freq * t)
    env = _env_ar(n, 0.02, 0.12)
    if decay > 0:
        env *= 0.55 + 0.45 * np.exp(-t / decay)
    return sig * env


def _kick(n: int) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    freq = 46.0 + 74.0 * np.exp(-t / 0.035)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    env = np.exp(-t / 0.15) * np.minimum(1.0, t / 0.003)
    return np.sin(phase) * env


def _hat(n: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0.0)  # brighten
    env = np.exp(-t / 0.025) * np.minimum(1.0, t / 0.002)
    return noise * env


def make_soundtrack(path: str | Path, duration: float, style: str = "synthwave", seed: int = 0) -> Path:
    """Write a stereo 16-bit WAV matching the requested duration."""
    preset = AUDIO_PRESETS.get(style, AUDIO_PRESETS["synthwave"])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2026 + seed)
    duration = max(1.0, float(duration))
    n_total = int(round(duration * SR))
    left = np.zeros(n_total, dtype=np.float64)
    right = np.zeros(n_total, dtype=np.float64)

    bpm = preset["bpm"]
    beat = 60.0 / bpm
    bar = 4.0 * beat
    root = preset["root"]
    chords = preset["chords"]
    n_bars = int(math.ceil(duration / bar)) + 1

    # Pre-generate percussion hits.
    kick_sig = _kick(int(0.36 * SR))

    for bar_idx in range(n_bars):
        bar_start = bar_idx * bar
        if bar_start >= duration + 0.2:
            break
        chord = chords[bar_idx % len(chords)]
        start_sample = int(round(bar_start * SR))
        bar_samples = int(round(bar * SR))

        # ---- pad -----------------------------------------------------------
        pad_level = preset["pad"]
        for j, semis in enumerate(chord):
            f = midi_hz(root + 12 + semis)
            n = bar_samples + int(0.5 * SR)
            for det, pan in ((-5.0, 0.25 + 0.08 * (j % 3)), (5.0, 0.75 - 0.08 * (j % 3))):
                sig = _pad_note(f, n, j + bar_idx, det, preset["bright"]) * _env_ar(n, preset["pad_cut"] * 0.7, 0.42)
                _add(left, start_sample, sig, pad_level * (1.0 - pan) * 0.42)
                _add(right, start_sample, sig, pad_level * pan * 0.42)

        # ---- bass ----------------------------------------------------------
        bass_level = preset["bass"]
        bass_f = midi_hz(root + chord[0] - 12) if root + chord[0] - 12 >= 28 else midi_hz(root + chord[0])
        if preset["arp"] < 0.4:
            # Driving pulse bass on eighth notes.
            for e in range(8):
                pos = int(round((bar_start + e * beat * 0.5) * SR))
                ns = int(beat * 0.5 * SR)
                sig = _bass_note(bass_f, ns, decay=0.16 if e % 2 == 0 else 0.08)
                _add(left, pos, sig, bass_level * 0.52)
                _add(right, pos, sig, bass_level * 0.52)
        else:
            ns = int(bar_samples * 0.98)
            sig = _bass_note(bass_f, ns, decay=0.9)
            _add(left, start_sample, sig, bass_level * 0.55)
            _add(right, start_sample, sig, bass_level * 0.55)

        # ---- arpeggio ------------------------------------------------------
        step = beat * preset["arp"]
        steps = max(1, int(round(bar / step)))
        pattern = preset["arp_pattern"]
        for s_idx in range(steps):
            note_semi = chord[pattern[s_idx % len(pattern)] % len(chord)]
            f = midi_hz(root + preset["arp_octave"] + note_semi)
            ns = int(min(bar - s_idx * step + 0.9, 2.4) * SR)
            sig = _pluck(f, ns, preset["decay"], preset["bright"])
            pos = int(round((bar_start + s_idx * step) * SR))
            pan = 0.34 if s_idx % 2 == 0 else 0.66
            gain = preset["arp_gain"] * (0.9 if s_idx % 4 else 1.0)
            _add(left, pos, sig, gain * (1.0 - pan))
            _add(right, pos, sig, gain * pan)
            # Echo throws.
            echo = preset["echo"]
            for d_mult, e_gain in ((2.0, echo), (4.0, echo * 0.42), (6.0, echo * 0.18)):
                epos = pos + int(round(step * d_mult * SR))
                _add(left, epos, sig, gain * e_gain * 0.62)
                _add(right, epos, sig, gain * e_gain * 0.38)

        # ---- percussion ----------------------------------------------------
        kick_beats = preset["kick"]
        if kick_beats:
            for b in range(4):
                if b in kick_beats:
                    pos = int(round((bar_start + b * beat) * SR))
                    g = 0.50 if b == 0 else 0.40
                    _add(left, pos, kick_sig, g * 0.9)
                    _add(right, pos, kick_sig, g * 0.9)
        hat_level = preset["hat"]
        if hat_level > 0:
            for h in range(8):
                if preset["arp"] < 0.4 or h % 2 == 1:
                    pos = int(round((bar_start + h * beat * 0.5 + (0.018 if h % 2 else 0.0)) * SR))
                    hsig = _hat(int(0.07 * SR), rng)
                    pan = 0.62 if h % 2 else 0.38
                    _add(left, pos, hsig, hat_level * (1.0 - pan) * 1.2)
                    _add(right, pos, hsig, hat_level * pan * 1.2)

    # Soft saturation + master fades.
    stereo = np.stack([left, right], axis=1)
    stereo = np.tanh(stereo * 1.25) / np.tanh(1.25)
    peak = float(np.max(np.abs(stereo))) or 1.0
    stereo = stereo / peak * 0.82
    fade_in = min(n_total, int(0.45 * SR))
    fade_out = min(n_total, int(min(1.6, duration * 0.25) * SR))
    if fade_in > 0:
        stereo[:fade_in] *= np.linspace(0.0, 1.0, fade_in)[:, None] ** 0.7
    if fade_out > 0:
        stereo[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)[:, None] ** 1.4

    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path
