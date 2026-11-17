"""Wire protocol of the audio firmware (UART 921600 8N1, ASCII lines; sits next to INFO / LOADW / SPEC / IMG).

PC -> board
    MIC:1\\n             start the microphone stream (frames + decisions); MIC:0\\n stops it
    INFO\\n / LOADW:n:crc\\n + blob      unchanged (ouroboros_v2 protocol): push a new .ouro model to the board
board -> PC (only while the stream is on)
    F:<seq>:<32 hex>\\n                       one 16-band log-mel frame, 16 u8 (q = (dB+100)/0.4), seq counts frames
    D:<seq>:<cls>:<conf>:<cycles>:<us>:<p0,..,p8>\\n    the SSM decision for the window of T frames ending at frame seq
                                              (conf in %, probabilities x1000, us = total ARM+PL time of the decision)
    P:<name=us,...>\\n                        PERF breakdown of the last decision (same names as the digits firmware)
    M:<seq>:<overruns>:<fifo_peak>\\n          mic health every ~2 s (PL FIFO overruns, peak fill)
    any other line is debug text and is shown in the log
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from . import spec as S


@dataclass
class BoardFrame:
    seq: int
    q: np.ndarray                       # (16,) uint8


@dataclass
class BoardDecision:
    seq: int
    cls: int
    conf: float                         # 0..1
    cycles: int
    us: int
    probs: np.ndarray
    perf: Optional[Dict[str, int]] = None


def frame_line(seq: int, q: np.ndarray) -> str:
    return "F:%d:%s" % (seq, bytes(np.asarray(q, np.uint8)).hex())


def decision_line(seq: int, cls: int, conf_pct: int, cycles: int, us: int, probs) -> str:
    return "D:%d:%d:%d:%d:%d:%s" % (seq, cls, conf_pct, cycles, us, ",".join(str(int(round(p * 1000))) for p in probs))


def parse_line(line: str):
    """-> BoardFrame | BoardDecision | ('P', dict) | ('M', seq, overruns, peak, alive) | None (not a protocol line)."""
    try:
        if line.startswith("F:"):
            _, seq, hx = line.split(":", 2)
            q = np.frombuffer(bytes.fromhex(hx), dtype=np.uint8)
            return BoardFrame(int(seq), q) if len(q) == S.N_MELS else None
        if line.startswith("D:"):
            f = line[2:].split(":")
            probs = np.array([int(v) / 1000.0 for v in f[5].split(",")])
            return BoardDecision(int(f[0]), int(f[1]), int(f[2]) / 100.0, int(f[3]), int(f[4]), probs)
        if line.startswith("P:"):
            return ("P", {k: int(v) for k, v in (kv.split("=") for kv in line[2:].split(",") if "=" in kv)})
        if line.startswith("M:"):
            f = line[2:].split(":")
            return ("M", int(f[0]), int(f[1]), int(f[2]), int(f[3]) if len(f) > 3 else 1)
    except (ValueError, IndexError):
        return None
    return None
