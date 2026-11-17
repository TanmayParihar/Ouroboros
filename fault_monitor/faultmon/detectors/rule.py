"""The rule-based baseline: a hand-designed program with thresholds calibrated on normal recordings.

What a practitioner would write without machine learning:

  features   spectral profile (16 band levels, gain removed), per-band temporal variability, impulsiveness,
             and the syllabic-modulation ratio (share of the loudness envelope's power at 2.5-8 Hz: voices have a
             strong 3-6 Hz rhythm, machines do not)
  gate       the window is a machine iff its profile is nearer (diagonal z-score distance) to one of the four stored
             machine templates than to any stored 'background' template (speech, other human sounds, ambient, other
             machines, silence: what a practitioner would record as the plant's usual non-machine sounds) and the
             window is not syllabic (voice rhythm)
  type       nearest machine template
  fault      variability / impulsiveness deviate from that machine's normal recordings (a percentile of the normal ones)

Everything is learned from the training split as means, spreads and percentiles: no gradients, no fault examples.
It runs on the laptop in numpy.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import numpy as np

from .. import spec as S
from .base import Detector

FRAME_RATE = S.FS / S.HOP
_FREQ = np.fft.rfftfreq(S.T, 1.0 / FRAME_RATE)
_SYL = (_FREQ >= 2.5) & (_FREQ <= 8.0)
_ALL = (_FREQ >= 0.3) & (_FREQ <= 14.0)
_HANN = np.hanning(S.T).astype(np.float32)


def features(q: np.ndarray) -> Dict[str, np.ndarray]:
    """q: (B, T, 16) u8 -> dict of per-window features."""
    X = np.asarray(q, dtype=np.float32) * S.Q_STEP_DB
    Xc = X - X.mean(axis=(1, 2), keepdims=True)
    env = X.mean(axis=2)
    env = env - env.mean(axis=1, keepdims=True)
    p = np.abs(np.fft.rfft(env * _HANN, axis=1)) ** 2
    return dict(prof=Xc.mean(axis=1), var=Xc.std(axis=1),
                flux=np.abs(np.diff(env, axis=1)).mean(axis=1),
                syll=p[:, _SYL].sum(axis=1) / (p[:, _ALL].sum(axis=1) + 1e-9))


class RuleDetector(Detector):
    name = "Rule-based"
    runs_on = "laptop (numpy, no ML)"

    def __init__(self, params: Dict):
        self.p = params

    # ------------------------------------------------------------------ calibration (normal data only)
    @classmethod
    def calibrate(cls, q: np.ndarray, y: np.ndarray, tag: np.ndarray, syll_pct: float = 99.5,
                  gate_pct: float = 99.0, fault_pct: float = 85.0) -> "RuleDetector":
        f = features(q)
        sel_alone = np.asarray(tag) == "machine"
        P = dict(mu={}, sd={}, vmu={}, vsd={}, fmu={}, fsd={}, gate={}, fthr={}, bmu={}, bsd={})
        syl = f["syll"][sel_alone & (y > 0)]
        P["syll_thr"] = float(np.percentile(syl, syll_pct))
        for k, m in enumerate(S.MACHINES):
            n = sel_alone & (y == 1 + 2 * k)                           # normal windows of this machine
            if n.sum() < 5:
                continue
            P["mu"][m], P["sd"][m] = f["prof"][n].mean(0), np.maximum(f["prof"][n].std(0), 0.7)
            P["vmu"][m], P["vsd"][m] = f["var"][n].mean(0), np.maximum(f["var"][n].std(0), 0.4)
            P["fmu"][m], P["fsd"][m] = float(f["flux"][n].mean()), float(max(f["flux"][n].std(), 0.05))
            d = cls._dist(f, P, m)[n]
            P["gate"][m] = float(np.percentile(d, gate_pct))
            P["fthr"][m] = float(np.percentile(cls._fault_score(f, P, m)[n], fault_pct))
        for t in sorted(set(np.asarray(tag).tolist())):                       # background templates
            if t.startswith("machine"):
                continue
            n = np.asarray(tag) == t
            if n.sum() >= 5:
                P["bmu"][t], P["bsd"][t] = f["prof"][n].mean(0), np.maximum(f["prof"][n].std(0), 0.7)
        if not P["mu"]:
            raise ValueError("no machine has >= 5 normal windows with tag 'machine' in the calibration data")
        return cls(P)

    @staticmethod
    def _dist(f, P, m):
        return (((f["prof"] - P["mu"][m]) / P["sd"][m]) ** 2).mean(axis=1)

    @staticmethod
    def _fault_score(f, P, m):
        return (((f["var"] - P["vmu"][m]) / P["vsd"][m]) ** 2).mean(axis=1) + 0.5 * ((f["flux"] - P["fmu"][m]) / P["fsd"][m]) ** 2

    # ------------------------------------------------------------------ inference
    def predict_probs(self, q: np.ndarray) -> np.ndarray:
        P, f = self.p, features(q)
        names = [m for m in S.MACHINES if m in P["mu"]]
        r = np.stack([self._dist(f, P, m) / P["gate"][m] for m in names], axis=1)      # <1: inside the template
        k = r.argmin(axis=1)
        if P["bmu"]:       # template likelihood: Gaussian per band (mean, spread), so broad background templates do not win by default
            def score(mu, sd):
                return -0.5 * ((((f["prof"] - mu) / sd) ** 2) + 2.0 * np.log(sd)).sum(axis=1)
            sms = np.stack([score(P["mu"][m], P["sd"][m]) for m in names], axis=1)
            k = sms.argmax(axis=1)
            sm = sms.max(axis=1)
            sb = np.stack([score(P["bmu"][t], P["bsd"][t]) for t in P["bmu"]], axis=1).max(axis=1)
            active = (sm > sb) & (f["syll"] < P["syll_thr"])
        else:
            active = (r.min(axis=1) < 1.0) & (f["syll"] < P["syll_thr"])
        probs = np.full((len(q), S.NUM_CLASSES), 0.0)
        for i in range(len(q)):
            if not active[i]:
                probs[i, 0] = 1.0
                continue
            m = names[k[i]]
            fs = self._fault_score(dict(var=f["var"][i:i + 1], flux=f["flux"][i:i + 1]), P, m)[0] / P["fthr"][m]
            cls = 1 + 2 * S.MACHINES.index(m) + int(fs > 1.0)
            conf = float(np.clip(0.5 + 0.5 * abs(np.log(max(fs, 1e-3))) / 2.0, 0.5, 0.99))
            probs[i] = (1.0 - conf) / (S.NUM_CLASSES - 1)
            probs[i, cls] = conf
        return probs

    def info(self):
        return dict(name=self.name, runs_on=self.runs_on, params=0, state_bytes=0, window_frames=S.T)

    # ------------------------------------------------------------------ persistence
    def save(self, path):
        def enc(o):
            if isinstance(o, dict):
                return {k: enc(v) for k, v in o.items()}
            return o.tolist() if isinstance(o, np.ndarray) else o
        Path(path).write_text(json.dumps(enc(self.p)))

    @classmethod
    def load(cls, path) -> "RuleDetector":
        raw = json.loads(Path(path).read_text())
        P = {}
        for k, v in raw.items():
            P[k] = {m: (np.array(a) if isinstance(a, list) else a) for m, a in v.items()} if isinstance(v, dict) else v
        return cls(P)
