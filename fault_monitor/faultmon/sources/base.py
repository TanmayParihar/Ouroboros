"""Audio sources.  ``read()`` returns whatever new data is available:

    frames     (n, 16) uint8 log-mel frames (computed here from audio, or received from the board)
    decisions  [BoardDecision] the board's own SSM decisions (board source only)
    level_db   RMS of the newest audio in dB re full scale (None when the source only has frames)
    text       debug lines from the board
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import gcd
from typing import List, Optional

import numpy as np
from scipy.signal import resample_poly

from .. import spec as S
from ..protocol import BoardDecision


@dataclass
class Chunk:
    frames: np.ndarray = field(default_factory=lambda: np.zeros((0, S.N_MELS), np.uint8))
    decisions: List[BoardDecision] = field(default_factory=list)
    level_db: Optional[float] = None
    text: List[str] = field(default_factory=list)
    perf: Optional[dict] = None
    health: Optional[tuple] = None
    ended: bool = False


class Source:
    name = "source"
    has_board = False

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def read(self, timeout: float = 0.05) -> Chunk:
        raise NotImplementedError


class StreamResampler:
    """Streaming sr_in -> S.FS conversion with a short history so block edges do not click."""

    def __init__(self, sr_in: int):
        self.sr_in = int(sr_in)
        g = gcd(S.FS, self.sr_in)
        self.up, self.down = S.FS // g, self.sr_in // g
        self.hist = np.zeros(8 * self.down, np.float32)
        self.pending = np.zeros(0, np.float32)

    def push(self, x: np.ndarray) -> np.ndarray:
        if self.sr_in == S.FS:
            return np.asarray(x, np.float32)
        self.pending = np.concatenate([self.pending, np.asarray(x, np.float32)])
        n = (len(self.pending) // self.down) * self.down
        if n == 0:
            return np.zeros(0, np.float32)
        blk, self.pending = self.pending[:n], self.pending[n:]
        y = resample_poly(np.concatenate([self.hist, blk]), self.up, self.down).astype(np.float32)
        y = y[len(self.hist) * self.up // self.down:]
        self.hist = np.concatenate([self.hist, blk])[-len(self.hist):]
        return y


def rms_db(x: np.ndarray) -> float:
    return float(10.0 * np.log10(np.mean(np.square(x, dtype=np.float64)) + 1e-12))
