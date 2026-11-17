"""Acoustic channel simulation: phone speaker -> room -> MAX9814 (AGC) -> XADC.

Training audio is clean DCASE / LibriSpeech / ESC-50 material, but the live demo plays it from a phone speaker
into the MAX9814.  Without this step a model trained on the clean files does noticeably worse live (the phone
cannot reproduce the low frequencies machines live in, the room adds reverb, the mic has a low-frequency noise
floor and the AGC re-scales everything).  ``apply_channel`` is applied to the whole mix; sounds that are NOT
played by the phone (people talking in the room) are added after the speaker/room stage with ``room_noise``.

All functions work on float arrays at ``spec.FS`` and take an ``np.random.Generator``.  A measured profile of
the real chain (scripts/calibrate_channel.py -> data/channel_profile.npz) narrows the random ranges.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from scipy import signal

from . import spec as S

CLIP = 0.8            # the divider keeps the XADC input within +-0.4 V of the 0.5 V mid-scale = +-0.8 full scale


def _db(x: float) -> float:
    return float(10.0 ** (x / 20.0))


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-20))


def set_rms(x: np.ndarray, level_db: float) -> np.ndarray:
    """Scale to a given RMS in dB re full scale."""
    return (x * (_db(level_db) / rms(x))).astype(np.float32)


# --------------------------------------------------------------------------- phone speaker
def _peaking(f0: float, q: float, gain_db: float):
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2 * np.pi * f0 / S.FS
    al = np.sin(w0) / (2 * q)
    b = np.array([1 + al * a, -2 * np.cos(w0), 1 - al * a])
    den = np.array([1 + al / a, -2 * np.cos(w0), 1 - al / a])
    return signal.tf2sos(b / den[0], den / den[0])


def speaker(x: np.ndarray, rng: np.random.Generator, hp_range=(150.0, 700.0), lp_range=(4500.0, 7300.0)) -> np.ndarray:
    """Small loudspeaker: high-pass (no bass), low-pass, a few resonances, mild saturation."""
    hp = rng.uniform(*hp_range)
    lp = rng.uniform(*lp_range)
    sos = [signal.butter(2, hp, "highpass", fs=S.FS, output="sos"),
           signal.butter(2, lp, "lowpass", fs=S.FS, output="sos")]
    for _ in range(rng.integers(1, 4)):
        sos.append(_peaking(rng.uniform(300, 4000), rng.uniform(1.5, 6.0), rng.uniform(-6, 7)))
    y = signal.sosfilt(np.vstack(sos), x.astype(np.float64))
    drive = rng.uniform(1.0, 3.0)
    peak = np.max(np.abs(y)) + 1e-9
    y = np.tanh(drive * y / peak) / np.tanh(drive) * peak                  # soft clipping at loud settings
    return y.astype(np.float32)


# --------------------------------------------------------------------------- room
def room(x: np.ndarray, rng: np.random.Generator, rt60_range=(0.04, 0.45)) -> np.ndarray:
    """Synthetic impulse response: direct path + exponentially decaying diffuse tail."""
    rt60 = rng.uniform(*rt60_range)
    n = int(S.FS * min(rt60 * 1.2, 0.6))
    t = np.arange(n) / S.FS
    tail = rng.standard_normal(n) * np.exp(-6.9 * t / rt60)
    tail[: int(0.003 * S.FS)] = 0.0
    drr = rng.uniform(-2.0, 12.0)                                          # direct-to-reverberant ratio, dB
    h = tail / (np.sqrt(np.sum(tail ** 2)) + 1e-12) * _db(-drr)
    h[0] += 1.0
    y = signal.fftconvolve(x, h)[: len(x)]
    return y.astype(np.float32)


# --------------------------------------------------------------------------- microphone
def mic_noise(n: int, rng: np.random.Generator, level_db: Optional[float] = None) -> np.ndarray:
    """Mic/ADC floor: low-frequency-heavy coloured noise (measured: mostly below 100 Hz) + optional mains hum."""
    level_db = rng.uniform(-82.0, -60.0) if level_db is None else level_db
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.maximum(np.fft.rfftfreq(n, 1.0 / S.FS), 20.0)
    alpha = rng.uniform(0.3, 1.4)
    shaped = np.fft.irfft(spec / (f / 100.0) ** (alpha / 1.0), n)
    y = set_rms(shaped, level_db).astype(np.float64)
    if rng.random() < 0.4:                                                  # 50/60 Hz hum
        f0 = rng.choice([50.0, 60.0])
        t = np.arange(n) / S.FS
        hum = sum(rng.uniform(0.2, 1.0) / k * np.sin(2 * np.pi * f0 * k * t + rng.uniform(0, 6.28)) for k in (1, 2, 3))
        y += hum * _db(level_db + rng.uniform(-6, 6)) / 1.5
    return y.astype(np.float32)


def agc(x: np.ndarray, rng: np.random.Generator, max_gain_db: float = 40.0) -> np.ndarray:
    """MAX9814 AGC: gain falls quickly when the level rises (attack ~ms) and recovers slowly (release ~s), 0..40 dB."""
    blk = 256
    n = len(x) // blk
    if n == 0:
        return x
    target = _db(rng.uniform(-24.0, -17.0))                                  # regulated output amplitude (RMS)
    att = 1.0 - np.exp(-blk / S.FS / rng.uniform(0.002, 0.01))
    rel = 1.0 - np.exp(-blk / S.FS / rng.uniform(0.5, 4.0))
    xb = x[: n * blk].reshape(n, blk)
    lvl = np.sqrt((xb.astype(np.float64) ** 2).mean(axis=1) + 1e-14)
    gmax = _db(max_gain_db)
    gain = np.empty(n)
    env = lvl[0]
    for i in range(n):
        env += (att if lvl[i] > env else rel) * (lvl[i] - env)
        gain[i] = min(gmax, max(1.0, target / (env + 1e-9)))
    g = np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * blk, gain)
    return (x * g).astype(np.float32)


# --------------------------------------------------------------------------- measured chain profile
_PROFILE = {"p": "unset"}


def get_profile():
    """data/channel_profile.npz (scripts/fit_channel.py) or None; cached."""
    if _PROFILE["p"] == "unset":
        _PROFILE["p"] = load_profile()
    return _PROFILE["p"]


def eq_from_bands(x: np.ndarray, gains_db: np.ndarray, bands_hz: np.ndarray) -> np.ndarray:
    """Linear-phase FIR whose gain follows ``gains_db`` at the band centres (flat beyond the outer bands)."""
    freq = np.concatenate([[0.0], bands_hz, [S.FS / 2.0]])
    g = np.concatenate([[gains_db[0]], gains_db, [gains_db[-1]]])
    h = signal.firwin2(511, freq, 10.0 ** (g / 20.0), fs=S.FS)
    return signal.fftconvolve(x, h, mode="same").astype(np.float32)


def _jitter(rng, n, sd):
    j = rng.standard_normal(n) * sd
    j = np.convolve(np.pad(j, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")           # smooth across bands
    return j + rng.uniform(-2.0, 2.0) * np.linspace(-1, 1, n)                              # random tilt


def measured_speaker(x: np.ndarray, rng: np.random.Generator, prof) -> np.ndarray:
    resp = prof["resp_db"] + _jitter(rng, len(prof["resp_db"]), max(1.5, 0.5 * float(np.mean(prof["resp_std"]))))
    resp = resp * rng.uniform(0.8, 1.2)                                                    # a bit more / less coloured
    return eq_from_bands(x, np.clip(resp, -30, 30), prof["bands_hz"])


# --------------------------------------------------------------------------- the whole chain
@dataclass
class ChannelCfg:
    speaker_p: float = 1.0           # probability that the source is played through a phone speaker
    level_db: tuple = (-52.0, -20.0)  # source RMS at the mic before AGC (dB re full scale)
    profile_p: float = 0.7           # probability of using the measured chain (when a profile exists)
    floor_db: tuple = (-82.0, -60.0)
    agc_p: float = 0.9


def load_profile(path=None):
    import os
    p = Path(path or os.environ.get("FM_CHANNEL_PROFILE") or Path(__file__).resolve().parents[1] / "data" / "channel_profile.npz")
    if p.exists():
        with np.load(p) as z:
            return {k: z[k] for k in z.files}
    return None


def apply_channel(played: np.ndarray, rng: np.random.Generator, ambient: Optional[np.ndarray] = None,
                  cfg: ChannelCfg = ChannelCfg(), played_level_db: Optional[float] = None,
                  ambient_level_db: Optional[float] = None) -> np.ndarray:
    """played: what the phone plays; ambient: sounds present in the room itself (voices, noise), not filtered
    by the phone.  Levels are RMS in dB re full scale at the mic (before the AGC); random in ``cfg.level_db``
    when not given.  Returns what the XADC would see (float, +-1 = full scale, clipped to +-0.8, 14-bit)."""
    n = len(played) if played is not None else len(ambient)
    y = np.zeros(n, np.float32)
    if played is not None and rms(played) > 1e-9:
        p = played
        prof = get_profile()
        if prof is not None and rng.random() < cfg.profile_p:
            p = measured_speaker(p, rng, prof)                                  # the real chain, with jitter
            p = room(p, rng, rt60_range=(0.04, 0.2))
        else:
            if rng.random() < cfg.speaker_p:
                p = speaker(p, rng)
            p = room(p, rng)
        y += set_rms(p, rng.uniform(*cfg.level_db) if played_level_db is None else played_level_db)
    if ambient is not None and rms(ambient) > 1e-9:
        a = room(ambient, rng, rt60_range=(0.04, 0.3)) if rng.random() < 0.5 else ambient
        y += set_rms(a, rng.uniform(*cfg.level_db) if ambient_level_db is None else ambient_level_db)
    nz = mic_noise(n, rng, rng.uniform(*cfg.floor_db))
    prof = get_profile()
    if prof is not None and rng.random() < cfg.profile_p:                      # the measured floor shape
        lvl_nz = 20 * np.log10(rms(nz) + 1e-12)
        nz = eq_from_bands(rng.standard_normal(n).astype(np.float32),
                           np.clip(prof["floor_prof_db"] + _jitter(rng, len(prof["floor_prof_db"]), 1.5), -30, 30), prof["bands_hz"])
        nz = set_rms(nz, lvl_nz)
    y += nz
    if rng.random() < cfg.agc_p:
        y = agc(y, rng)
    y = np.clip(y, -CLIP, CLIP)
    return (np.round(y * S.ADC_FULL) / S.ADC_FULL).astype(np.float32)             # 14-bit codes
