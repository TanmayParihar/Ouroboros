"""Audio sources that compute the log-mel frames on the PC: laptop microphone and WAV playback."""
from __future__ import annotations

import queue
import time
from pathlib import Path
from typing import List, Optional, Sequence

import numpy as np

from .. import spec as S
from .. import frontend as F
from .base import Chunk, Source, StreamResampler, rms_db


def list_input_devices():
    import sounddevice as sd
    return [(i, d["name"], int(d["default_samplerate"])) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


class LaptopMicSource(Source):
    """The laptop's microphone (sounddevice).  Phone speaker -> laptop mic; frames are computed on the PC."""

    name = "laptop microphone"

    def __init__(self, device: Optional[int] = None, gain_db: float = 0.0):
        import sounddevice as sd
        self.sd, self.device, self.gain = sd, device, 10.0 ** (gain_db / 20.0)
        info = sd.query_devices(device, "input")
        self.sr = int(info["default_samplerate"])
        self.q: "queue.Queue[np.ndarray]" = queue.Queue()
        self.rs, self.fs = StreamResampler(self.sr), F.FrameStream()
        self.stream = None

    def start(self):
        def cb(indata, frames, t, status):
            self.q.put(indata[:, 0].copy())
        self.stream = self.sd.InputStream(device=self.device, channels=1, samplerate=self.sr, dtype="float32",
                                          blocksize=self.sr // 20, callback=cb)
        self.stream.start()

    def stop(self):
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None

    def read(self, timeout=0.05) -> Chunk:
        try:
            x = [self.q.get(timeout=timeout)]
        except queue.Empty:
            return Chunk()
        while not self.q.empty():
            x.append(self.q.get_nowait())
        y = self.rs.push(np.concatenate(x)) * self.gain
        return Chunk(frames=self.fs.push(y), level_db=rms_db(y) if len(y) else None)


class WavSource(Source):
    """Plays WAV files (a playlist) as if they came from the microphone, at real time (or ``speed`` x).

    ``channel=True`` sends the audio through the phone-speaker / room / MAX9814 simulation first, so a clean file
    sounds like it does when played from a phone into the mic.  ``speaker=True`` also plays it out loud."""

    name = "WAV playback"

    def __init__(self, files: Sequence = (), speed: float = 1.0, loop: bool = False, channel: bool = False, speaker: bool = False,
                 seed: int = 0, waves: Sequence = ()):
        self.files, self.speed, self.loop, self.channel, self.speaker = [Path(f) for f in files], speed, loop, channel, speaker
        self.waves = [np.asarray(w, np.float32) for w in waves]          # already at S.FS
        self.rng = np.random.default_rng(seed)
        self.fs = F.FrameStream()
        self._wave = None
        self._pos = 0
        self._t0 = 0.0

    @staticmethod
    def load(path, channel: bool = False, rng=None) -> np.ndarray:
        import soundfile as sf
        from scipy.signal import resample_poly
        from math import gcd
        x, sr = sf.read(str(path), dtype="float32", always_2d=False)
        if x.ndim > 1:
            x = x.mean(axis=1)
        if sr != S.FS:
            g = gcd(S.FS, sr)
            x = resample_poly(x, S.FS // g, sr // g).astype(np.float32)
        if channel:
            from .. import channel as C
            x = C.apply_channel(C.set_rms(x, -35.0) if np.any(x) else x, rng or np.random.default_rng(0), cfg=C.ChannelCfg(level_db=(-40.0, -28.0)))
        return x

    def start(self):
        parts = [self.load(f, self.channel, self.rng) for f in self.files] + self.waves
        self._wave = np.concatenate(parts)
        self._pos, self._t0 = 0, time.monotonic()
        if self.speaker:
            import sounddevice as sd
            sd.play(self._wave, S.FS)

    def stop(self):
        if self.speaker:
            import sounddevice as sd
            sd.stop()

    def read(self, timeout=0.05) -> Chunk:
        if self._wave is None:
            return Chunk()
        due = int((time.monotonic() - self._t0) * S.FS * self.speed)
        end = min(due, len(self._wave))
        if end <= self._pos:
            if self._pos >= len(self._wave):
                if self.loop:
                    self._pos, self._t0 = 0, time.monotonic()
                    return Chunk()
                return Chunk(ended=True)
            time.sleep(timeout)
            return Chunk()
        x = self._wave[self._pos:end]
        self._pos = end
        return Chunk(frames=self.fs.push(x), level_db=rms_db(x))
