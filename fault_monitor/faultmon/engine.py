"""The live engine: source -> frames -> rolling window -> the three detectors -> events (no GUI code in here).

Every detector is fed the SAME window of frames.  With the board source the SSM decision is the one the accelerator
computed on the board; otherwise the bit-exact simulator produces it on the PC (the card says which).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np

from . import spec as S
from .detectors.base import Decision, Detector
from .sources.base import Chunk, Source
from .sources.board import WARM_FRAMES

DEBOUNCE = 2            # a displayed state changes after this many consecutive identical raw decisions


@dataclass
class Event:
    t: float
    n_frames: int                       # frames received when the window ended
    provisional: bool                   # window not yet full (warm-up, tiled)
    window: np.ndarray                  # (T, 16) u8
    decisions: Dict[str, Decision]
    stable: Dict[str, int]              # debounced class per detector
    level_db: Optional[float] = None
    ssm_source: str = "simulator"
    perf: Optional[dict] = None
    skipped: int = 0


class Engine:
    def __init__(self, source: Source, detectors: Dict[str, Detector], ssm_key: str = "ssm",
                 on_event: Optional[Callable[[Event], None]] = None,
                 on_frames: Optional[Callable[[np.ndarray, Optional[float]], None]] = None,
                 on_text: Optional[Callable[[str], None]] = None, on_end: Optional[Callable[[], None]] = None):
        self.src, self.dets, self.ssm_key = source, detectors, ssm_key
        self.on_event, self.on_frames, self.on_text, self.on_end = on_event, on_frames, on_text, on_end
        self.frames: List[np.ndarray] = []                    # every frame since start (u8, 16 B each)
        self.events: List[Event] = []
        self._hist = {k: deque(maxlen=DEBOUNCE) for k in detectors}
        self._stable = {k: 0 for k in detectors}
        self._stop = threading.Event()
        self._th: Optional[threading.Thread] = None
        self.error: Optional[str] = None

    # ------------------------------------------------------------------ control
    def start(self):
        self.src.start()
        self._stop.clear()
        self._th = threading.Thread(target=self._run, daemon=True, name="engine")
        self._th.start()

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=3.0)
        try:
            self.src.stop()
        except Exception:                                       # noqa: BLE001
            pass

    # ------------------------------------------------------------------ helpers
    def _window(self, n: int) -> np.ndarray:
        w = np.stack(self.frames[max(0, n - S.T):n])
        return w if len(w) == S.T else np.tile(w, (S.T // len(w) + 1, 1))[:S.T]

    def _debounce(self, key: str, cls: int) -> int:
        h = self._hist[key]
        h.append(cls)
        if len(h) == DEBOUNCE and len(set(h)) == 1:
            self._stable[key] = cls
        return self._stable[key]

    def _decide(self, n: int, level: Optional[float], board=None, skipped: int = 0, perf=None):
        win = self._window(n)
        dec: Dict[str, Decision] = {}
        for key, det in self.dets.items():
            if key == self.ssm_key and board is not None:
                dec[key] = Decision(board.cls, board.probs, board.us / 1000.0, dict(cycles=board.cycles, board=True))
            else:
                dec[key] = det.decide(win)
        stable = {k: self._debounce(k, d.cls) for k, d in dec.items()}
        ev = Event(time.time(), n, n < S.T, win, dec, stable, level, "Styx board" if board is not None else "simulator",
                   perf if board is not None else None, skipped)
        self.events.append(ev)
        if self.on_event:
            self.on_event(ev)

    # ------------------------------------------------------------------ thread
    def _run(self):
        last_tick, level = 0, None
        try:
            while not self._stop.is_set():
                ch: Chunk = self.src.read(0.05)
                for line in ch.text:
                    if self.on_text:
                        self.on_text(line)
                if ch.level_db is not None:
                    level = ch.level_db
                if len(ch.frames):
                    self.frames.extend(list(ch.frames))
                    if self.on_frames:
                        self.on_frames(ch.frames, level)
                n = len(self.frames)
                if self.src.has_board:
                    for d in ch.decisions:                       # one event per board decision
                        self._decide(min(n, d.seq + 1), level, board=d, perf=ch.perf)
                elif n >= WARM_FRAMES:
                    tick = (n // S.DECIDE_EVERY) * S.DECIDE_EVERY
                    if tick > last_tick and tick >= WARM_FRAMES:
                        skipped = max(0, (tick - last_tick) // S.DECIDE_EVERY - 1)
                        last_tick = tick
                        self._decide(tick, level, skipped=skipped)
                if ch.ended:
                    break
        except Exception as e:                                  # noqa: BLE001
            self.error = "%s: %s" % (type(e).__name__, e)
            if self.on_text:
                self.on_text("ENGINE ERROR " + self.error)
        finally:
            if self.on_end:
                self.on_end()

    # ------------------------------------------------------------------ session recording
    def save(self, path) -> Path:
        """frames + decisions of the session (for offline analysis / re-labelling)."""
        p = Path(path)
        names = list(self.dets)
        np.savez_compressed(
            p, frames=np.stack(self.frames) if self.frames else np.zeros((0, S.N_MELS), np.uint8),
            n_frames=np.array([e.n_frames for e in self.events]),
            cls=np.array([[e.decisions[k].cls for k in names] for e in self.events]),
            conf=np.array([[e.decisions[k].confidence for k in names] for e in self.events]),
            latency_ms=np.array([[e.decisions[k].latency_ms for k in names] for e in self.events]),
            names=np.array(names))
        return p
