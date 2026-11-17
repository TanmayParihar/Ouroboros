"""Procedural machine / voice sounds.  ONLY for unit tests and for developing the pipeline before the real
datasets are available.  They are not a substitute for DCASE/MIMII recordings: nothing measured on them is
a result about real machines.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from . import spec as S

DUR = 10.0


def _t(dur):
    return np.arange(int(dur * S.FS)) / S.FS


def _band_noise(n, rng, lo, hi):
    sos = signal.butter(3, [lo, min(hi, S.FS / 2 - 100)], "bandpass", fs=S.FS, output="sos")
    return signal.sosfilt(sos, rng.standard_normal(n))


def _click(n, rng, pos, f=2500.0, tau=0.004, amp=1.0):
    y = np.zeros(n)
    m = int(0.05 * S.FS)
    k = np.arange(m) / S.FS
    c = amp * np.exp(-k / tau) * np.sin(2 * np.pi * f * k)
    for p in np.atleast_1d(pos):
        p = int(p)
        if 0 <= p < n:
            e = min(n, p + m)
            y[p:e] += c[: e - p]
    return y


def machine(kind: str, fault: bool, rng: np.random.Generator, dur: float = DUR, mid: int = 0) -> np.ndarray:
    """One 10 s clip of a fan / pump / slider / valve.  ``mid`` seeds the per-machine character (like DCASE ids)."""
    r0 = np.random.default_rng(1000 + mid * 17 + sum(map(ord, kind)))
    t = _t(dur)
    n = len(t)
    if kind == "fan":
        f_rot = r0.uniform(22, 38) * (1 + 0.01 * rng.standard_normal())
        bpf = 7 * f_rot
        y = sum((0.6 ** k) * np.sin(2 * np.pi * bpf * k * t + r0.uniform(0, 6)) for k in range(1, 9))
        y += 0.8 * _band_noise(n, rng, 200, 2500)
        if fault:
            y *= 1 + 0.5 * np.sin(2 * np.pi * f_rot * t)
            y += 0.5 * np.sin(2 * np.pi * 1900 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.7 * t))
            bursts = (rng.random(n // 400 + 1) < 0.08).repeat(400)[:n]
            y += 1.2 * bursts * _band_noise(n, rng, 1000, 5000)
    elif kind == "pump":
        f_line = r0.choice([100.0, 120.0])
        y = sum((0.7 ** k) * np.sin(2 * np.pi * f_line * k * t) for k in range(1, 7))
        y += 0.5 * np.sin(2 * np.pi * 5 * 29.5 * t)
        y += 0.6 * _band_noise(n, rng, 300, 3000)
        if fault:
            imp = (rng.random(n) < 40.0 / S.FS).astype(float)
            y += 6.0 * signal.sosfilt(signal.butter(2, [1000, 6000], "bandpass", fs=S.FS, output="sos"), imp) \
                * (0.6 + 0.4 * np.sin(2 * np.pi * 0.4 * t))
    elif kind == "slider":
        period = r0.uniform(2.5, 4.0)
        y = np.zeros(n)
        p = rng.uniform(0, period)
        while p < dur:
            stroke = period * 0.55 * max(0.3, 1 + (0.35 * rng.standard_normal() if fault else 0.03 * rng.standard_normal()))
            i0, i1 = int(p * S.FS), min(n, int((p + stroke) * S.FS))
            tt = np.arange(i1 - i0) / S.FS
            ph = 2 * np.pi * np.cumsum(300 + 600 * tt / max(stroke, 0.1)) / S.FS
            y[i0:i1] += 0.7 * np.sin(ph) + 0.3 * np.sin(2 * ph)
            if fault:
                y[i0:i1] += 0.9 * _band_noise(i1 - i0, rng, 800, 3000) * (0.5 + 0.5 * np.sin(2 * np.pi * 40 * tt))
            if not (fault and rng.random() < 0.3):
                y += _click(n, rng, [i0, i1], amp=2.0)
            p += period * max(0.4, 1 + (0.3 * rng.standard_normal() if fault else 0.02 * rng.standard_normal()))
        y += 0.15 * _band_noise(n, rng, 100, 1500)
    else:   # valve
        gap = r0.uniform(1.5, 3.0)
        y = 0.1 * _band_noise(n, rng, 100, 1000)
        p = rng.uniform(0, gap)
        while p < dur:
            i0 = int(p * S.FS)
            y += _click(n, rng, [i0], f=1800.0, amp=3.0)
            L = int(S.FS * (0.9 if fault else 0.4))
            e = min(n, i0 + L)
            env = np.exp(-np.arange(e - i0) / (0.35 * S.FS))
            y[i0:e] += 0.8 * env * _band_noise(e - i0, rng, 1000, 4000)
            if fault:
                y += _click(n, rng, i0 + np.arange(1, 6) * int(0.06 * S.FS), f=1400.0, amp=1.5)
            else:
                y += _click(n, rng, [i0 + int(0.4 * S.FS)], f=2200.0, amp=2.0)
            p += gap * max(0.5, 1 + 0.1 * rng.standard_normal())
    y = y / (np.sqrt(np.mean(y ** 2)) + 1e-9)
    return y.astype(np.float32)


def voice(rng: np.random.Generator, dur: float = DUR) -> np.ndarray:
    """Speech-like: glottal harmonics through moving formants, 3-6 Hz syllabic envelope with pauses."""
    n = int(dur * S.FS)
    t = np.arange(n) / S.FS
    f0 = rng.uniform(95, 230) * (1 + 0.12 * np.sin(2 * np.pi * rng.uniform(0.2, 0.8) * t + rng.uniform(0, 6)))
    ph = 2 * np.pi * np.cumsum(f0) / S.FS
    src = sum(np.sin(k * ph) / k for k in range(1, 30))
    out = np.zeros(n)
    seg = int(0.12 * S.FS)
    for i in range(0, n, seg):
        f1, f2, f3 = rng.uniform(300, 800), rng.uniform(900, 2200), rng.uniform(2300, 3300)
        sos = np.vstack([signal.butter(2, [f - 0.15 * f, f + 0.15 * f], "bandpass", fs=S.FS, output="sos") for f in (f1, f2, f3)])
        out[i:i + seg] = signal.sosfilt(sos, src[i:i + seg] + 0.0) * 1.0
    syll = np.clip(np.sin(2 * np.pi * rng.uniform(3.0, 5.5) * t + rng.uniform(0, 6)) + 0.3, 0, None)
    pauses = np.repeat((rng.random(n // int(0.6 * S.FS) + 1) > 0.25).astype(float), int(0.6 * S.FS))[:n]
    y = out * syll * pauses + 0.02 * rng.standard_normal(n)
    return (y / (np.sqrt(np.mean(y ** 2)) + 1e-9)).astype(np.float32)


def ambient(rng: np.random.Generator, dur: float = DUR) -> np.ndarray:
    """Pink-ish room noise with a few random events (door, clap)."""
    n = int(dur * S.FS)
    y = _band_noise(n, rng, 60, 4000) * 0.3
    y += _click(n, rng, rng.integers(0, n, rng.integers(1, 6)), f=rng.uniform(500, 3000), tau=0.02, amp=3.0)
    return (y / (np.sqrt(np.mean(y ** 2)) + 1e-9)).astype(np.float32)
