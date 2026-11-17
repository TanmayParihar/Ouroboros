"""Replay frames that were recorded earlier (from the board, via 'Save session' or scripts/live_probe.py): no audio, no hardware.

The detectors run on the recorded frames exactly as they do live, so this is an offline demo and a way to look at a past session again.
"""
from __future__ import annotations

import time

import numpy as np

from .. import spec as S
from .base import Chunk, Source


class FrameReplaySource(Source):
    name = "replay of frames recorded from the board"

    def __init__(self, frames: np.ndarray, speed: float = 1.0, loop: bool = False):
        self.frames = np.asarray(frames, np.uint8).reshape(-1, S.N_MELS)
        self.speed, self.loop = float(speed), loop
        self._pos = 0
        self._t0 = 0.0

    def start(self):
        self._pos, self._t0 = 0, time.monotonic()

    def read(self, timeout=0.05) -> Chunk:
        due = int((time.monotonic() - self._t0) * self.speed * S.FS / S.HOP)
        end = min(due, len(self.frames))
        if end <= self._pos:
            if self._pos >= len(self.frames):
                if self.loop:
                    self._pos, self._t0 = 0, time.monotonic()
                    return Chunk()
                return Chunk(ended=True)
            time.sleep(timeout)
            return Chunk()
        q = self.frames[self._pos:end]
        self._pos = end
        return Chunk(frames=q.copy())                       # level_db None: the app derives the mic level from the frames
