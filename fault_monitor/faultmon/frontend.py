"""The audio front end: waveform (15.024 kHz) -> 16-band log-mel frames (u8) -> normalised window (u16).

One definition for everything.  The ARM firmware (firmware/src/fe.c) implements the same arithmetic in float C and
is checked against this module on the host (tests/test_fe_c.py); the board streams the u8 frames it computed to the PC,
so the PC-side CNN / rule-based detectors and the bit-exact SSM simulator see exactly the board's input.

    frame (1024 samples) - mean -> Hann -> |rfft|^2 / 256^2 -> 16 triangular mel filters (peak 1)
      -> 10 log10(. + 1e-10) dB re full scale -> q = round((dB + 100) / 0.4)  clipped to 0..250   [u8]
    window (T x 16 q) -> d = q - mean(q) -> u16 = 32768 + d * 65535 / 300  (integer arithmetic, clipped)  [SPEC payload]
"""
from __future__ import annotations

from functools import lru_cache
from typing import List

import numpy as np
from scipy import fft as sfft

from . import spec as S


@lru_cache(maxsize=1)
def hann() -> np.ndarray:
    n = np.arange(S.N_FFT)
    return (0.5 - 0.5 * np.cos(2.0 * np.pi * n / S.N_FFT)).astype(np.float32)          # periodic Hann


def hz_to_mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def mel_to_hz(m):
    return 700.0 * (10.0 ** (np.asarray(m, dtype=np.float64) / 2595.0) - 1.0)


@lru_cache(maxsize=1)
def mel_matrix() -> np.ndarray:
    """(N_MELS, N_FFT/2+1) triangular filters, peak 1, edges equally spaced on the mel scale."""
    edges = mel_to_hz(np.linspace(hz_to_mel(S.FMIN), hz_to_mel(S.FMAX), S.N_MELS + 2))
    f = np.arange(S.N_FFT // 2 + 1) * (S.FS / S.N_FFT)
    m = np.zeros((S.N_MELS, len(f)), dtype=np.float64)
    for b in range(S.N_MELS):
        lo, mid, hi = edges[b], edges[b + 1], edges[b + 2]
        up = (f - lo) / (mid - lo)
        down = (hi - f) / (hi - mid)
        m[b] = np.clip(np.minimum(up, down), 0.0, None)
    return m.astype(np.float32)


def band_centres_hz() -> np.ndarray:
    edges = mel_to_hz(np.linspace(hz_to_mel(S.FMIN), hz_to_mel(S.FMAX), S.N_MELS + 2))
    return edges[1:-1]


def frames_to_q(frames: np.ndarray) -> np.ndarray:
    """(n, N_FFT) float32 in full-scale units (+-1) -> (n, N_MELS) uint8."""
    frames = np.asarray(frames, dtype=np.float32)
    x = (frames - frames.mean(axis=1, keepdims=True)) * hann()
    p = np.abs(sfft.rfft(x, axis=1)) ** 2 / np.float32(256.0 * 256.0)
    mel = p @ mel_matrix().T                                                     # (n, N_MELS)
    db = 10.0 * np.log10(mel + np.float32(S.DB_EPS))
    return np.clip(np.round((db + S.Q_OFFSET_DB) / S.Q_STEP_DB), 0, S.Q_MAX).astype(np.uint8)


def n_frames(n_samples: int) -> int:
    return 0 if n_samples < S.N_FFT else 1 + (n_samples - S.N_FFT) // S.HOP


def waveform_to_q(x: np.ndarray) -> np.ndarray:
    """Waveform (float, +-1 = full scale, at S.FS) -> (n_frames, N_MELS) uint8 log-mel frames."""
    x = np.asarray(x, dtype=np.float32)
    n = n_frames(len(x))
    if n == 0:
        return np.zeros((0, S.N_MELS), np.uint8)
    idx = np.arange(S.N_FFT)[None, :] + S.HOP * np.arange(n)[:, None]
    return frames_to_q(x[idx])


def codes_to_float(codes: np.ndarray) -> np.ndarray:
    """14-bit PL samples (DC 8192) -> float full scale."""
    return (np.asarray(codes, dtype=np.float32) - S.ADC_ZERO) / S.ADC_FULL


class FrameStream:
    """Incremental front end for live sources: push samples, get the new q frames."""

    def __init__(self):
        self.buf = np.zeros(0, dtype=np.float32)

    def push(self, x: np.ndarray) -> np.ndarray:
        self.buf = np.concatenate([self.buf, np.asarray(x, dtype=np.float32)])
        n = n_frames(len(self.buf))
        if n == 0:
            return np.zeros((0, S.N_MELS), np.uint8)
        q = waveform_to_q(self.buf[: S.N_FFT + (n - 1) * S.HOP])
        self.buf = self.buf[n * S.HOP:]
        return q

    def reset(self):
        self.buf = np.zeros(0, dtype=np.float32)


# --------------------------------------------------------------------------- window normalisation
def _idiv_trunc(a: np.ndarray, b: int) -> np.ndarray:
    """Integer division truncating toward zero (C semantics)."""
    return np.sign(a) * (np.abs(a) // b)


def window_u16(q: np.ndarray) -> np.ndarray:
    """(…, T, N_MELS) uint8 -> (…, T*N_MELS) uint16: the SPEC payload.  Pure integer arithmetic, so the firmware
    reproduces it exactly.  Removes the overall gain (phone volume, distance, mic AGC) and keeps spectral shape."""
    q = np.asarray(q)
    lead = q.shape[:-2]
    flat = q.reshape(lead + (-1,)).astype(np.int64)
    n = flat.shape[-1]
    s = flat.sum(axis=-1, keepdims=True)
    d = flat * n - s                                                   # n * (q - mean)
    v = 32768 + _idiv_trunc(d * 65535, n * S.SPAN_Q)
    return np.clip(v, 0, 65535).astype(np.uint16)


def window_float(q: np.ndarray) -> np.ndarray:
    """Same as window_u16 but as the float [0,1] model input (what training and the CNN use)."""
    return window_u16(q).astype(np.float32) / 65535.0


def q_to_db(q: np.ndarray) -> np.ndarray:
    return np.asarray(q, dtype=np.float32) * S.Q_STEP_DB - S.Q_OFFSET_DB


def window_slices(q: np.ndarray, hop: int = S.DECIDE_EVERY) -> List[np.ndarray]:
    """All full windows (T frames) of a (n, 16) frame array at the given hop."""
    return [q[i:i + S.T] for i in range(0, len(q) - S.T + 1, hop)]
