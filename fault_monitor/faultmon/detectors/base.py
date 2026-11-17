"""Detector interface: every detector turns the same (T x 16) window of u8 log-mel frames into a decision.

``predict_probs`` is the batch API used by the evaluation (B, T, 16) -> (B, 9); ``decide`` is the single-window API
used by the live engine.  Class 0 means "no machine": the detector stays quiet; classes 1..8 are
(machine, normal|fault)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np

from .. import spec as S


@dataclass
class Decision:
    cls: int
    probs: np.ndarray
    latency_ms: float = 0.0
    detail: Dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return S.LABELS[self.cls]

    @property
    def active(self) -> bool:
        return self.cls > 0

    @property
    def machine(self) -> Optional[str]:
        return S.class_info(self.cls)[0]

    @property
    def fault(self) -> bool:
        return S.class_info(self.cls)[1]

    @property
    def confidence(self) -> float:
        return float(self.probs[self.cls])


class Detector:
    name = "detector"
    runs_on = "laptop"

    def predict_probs(self, q: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def decide(self, q_window: np.ndarray) -> Decision:
        t0 = time.perf_counter()
        p = self.predict_probs(np.asarray(q_window)[None])[0]
        return Decision(int(np.argmax(p)), p, (time.perf_counter() - t0) * 1000.0)

    def info(self) -> Dict:
        return dict(name=self.name, runs_on=self.runs_on)


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)
