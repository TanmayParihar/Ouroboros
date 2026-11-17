"""The Styx board as an audio source: the PL samples the MAX9814 (XADC), the ARM computes the log-mel frames and runs
the SSM on the accelerator, and streams ``F:`` frames and ``D:`` decisions to the PC (faultmon/protocol.py).

``FakeBoardTransport`` is an in-process stand-in that speaks the same protocol (frames from a waveform, decisions from
the bit-exact simulator, at real-time pace): it tests the PC stack and demos the app without hardware.
"""
from __future__ import annotations

import time
import zlib
from collections import deque
from typing import Deque, Optional

import numpy as np

from .. import spec as S
from .. import frontend as F
from .. import protocol as P
from ..detectors.ssm import SsmDetector
from .base import Chunk, Source

from .. import V2_ROOT  # noqa: F401
from ouroboros.transport.base import Transport                     # noqa: E402
from ouroboros.transport.serial_uart import SerialTransport, list_ports   # noqa: E402,F401
from ouroboros.protocol import OuroborosProtocol, ProtocolError    # noqa: E402,F401
from ouroboros.bundle import ModelBundle                           # noqa: E402

WARM_FRAMES = S.T // 2


class BoardSource(Source):
    name = "Styx board (MAX9814 -> XADC -> ARM front end -> SSM accelerator)"
    has_board = True

    def __init__(self, bundle: Optional[ModelBundle] = None, port: str = "auto", baud: int = 921600, push: bool = True,
                 transport: Optional[Transport] = None, log=None):
        self.bundle, self.push = bundle, push
        self.t = transport or SerialTransport(port=port, baud=baud)
        self.log = log or (lambda s: None)
        self.info = None
        self.pushed = False
        self.perf = None

    def start(self):
        # a previous session may have died while the board was still streaming (it then only listens for MIC:0)
        if not self.t.is_open:
            self.t.open()
        self.t.write(b"MIC:0\n")
        time.sleep(0.6)
        self.t.reset_input()
        proto = OuroborosProtocol(self.t, log=self.log)
        self.info = proto.connect()
        if self.info is None:
            raise ProtocolError("the board did not answer INFO: is the fault-monitor firmware running (deploy_board.bat)?")
        if self.info.patch != S.N_MELS or self.info.height != 1:
            raise ProtocolError("the board runs a different model (INFO %s); push a fault-monitor .ouro" % (self.info,))
        if self.bundle is not None and self.push and self.info.crc32 != self.bundle.crc32:
            proto.load_weights(self.bundle.blob)
            self.pushed = True
            self.info = proto.info() or self.info
        self.t.reset_input()
        self.t.write(b"MIC:1\n")

    def stop(self):
        try:
            self.t.write(b"MIC:0\n")
        finally:
            self.t.close()

    def read(self, timeout=0.05) -> Chunk:
        c = Chunk()
        frames = []
        deadline = time.monotonic() + timeout
        while True:
            line = self.t.read_line(max(0.0, deadline - time.monotonic()) if not frames and not c.decisions else 0.0)
            if line is None:
                break
            m = P.parse_line(line)
            if isinstance(m, P.BoardFrame):
                frames.append(m.q)
            elif isinstance(m, P.BoardDecision):
                m.perf = self.perf
                c.decisions.append(m)
            elif isinstance(m, tuple) and m[0] == "P":
                self.perf = m[1]
                c.perf = m[1]
            elif isinstance(m, tuple) and m[0] == "M":
                c.health = m[1:]
            elif line:
                c.text.append(line)
            if time.monotonic() >= deadline:
                break
        if frames:
            c.frames = np.stack(frames).astype(np.uint8)
        return c


class FakeBoardTransport(Transport):
    """Firmware stand-in: INFO / LOADW / MIC with frames and decisions for a given waveform, paced in real time."""

    def __init__(self, wave: np.ndarray, detector: SsmDetector, speed: float = 1.0):
        self.det, self.speed = detector, speed
        self.q = F.waveform_to_q(wave)
        self._open, self._rx, self._tx = False, bytearray(), deque()          # type: bool, bytearray, Deque[str]
        self._t0 = None
        self._next = 0

    def open(self):
        self._open = True

    def close(self):
        self._open = False

    @property
    def is_open(self):
        return self._open

    def reset_input(self):
        self._tx.clear()

    def write(self, data: bytes):
        self._rx += data
        while b"\n" in self._rx:
            i = self._rx.find(b"\n")
            hdr = bytes(self._rx[:i]).decode("ascii", "replace").strip()
            if hdr.startswith("LOADW:"):
                n = int(hdr.split(":")[1])
                if len(self._rx) < i + 1 + n:
                    return
                blob = bytes(self._rx[i + 1:i + 1 + n])
                del self._rx[:i + 1 + n]
                self._tx.append("OK:LOADW:%08x" % (zlib.crc32(blob) & 0xFFFFFFFF))
                continue
            del self._rx[:i + 1]
            if hdr == "INFO":
                c = self.det.cfg
                self._tx.append("INFO:2:%d:%d:%d:%d:%d:%d:%d:%d:%08x:16" % (
                    c["num_layers"], c["d_model"], c["d_inner"], c["patch_size"], c["image_height"], c["image_width"],
                    c["image_channels"], c["num_classes"], self.det.bundle.crc32))
            elif hdr == "MIC:1":
                self._t0, self._next = time.monotonic(), 0
            elif hdr == "MIC:0":
                self._t0 = None

    def _produce(self):
        if self._t0 is None:
            return
        elapsed = (time.monotonic() - self._t0) * self.speed
        while self._next < len(self.q) and (S.N_FFT + self._next * S.HOP) / S.FS <= elapsed:
            k = self._next
            self._tx.append(P.frame_line(k, self.q[k]))
            self._next += 1
            n = k + 1
            if n >= WARM_FRAMES and n % S.DECIDE_EVERY == 0:
                win = self.q[max(0, n - S.T):n]
                if len(win) < S.T:
                    win = np.tile(win, (S.T // len(win) + 1, 1))[:S.T]
                t0 = time.perf_counter()
                p = self.det.predict_probs(win[None])[0]
                us = int((time.perf_counter() - t0) * 1e6)
                cls = int(p.argmax())
                self._tx.append("P:patch=2000,inproj=29000,conv=9000,ssm_params=500,ssm_feed=10000,ssm_wait=1000,ssm_drain=17000,"
                                "gate=6000,outproj=17000,head=500,total=%d" % min(us, 95000))
                self._tx.append(P.decision_line(k, cls, int(round(p[cls] * 100)), 91000, min(us, 95000), p))

    def read_line(self, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            self._produce()
            if self._tx:
                return self._tx.popleft()
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.003)
