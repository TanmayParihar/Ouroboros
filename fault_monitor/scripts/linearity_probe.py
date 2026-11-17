"""Is the real chain linear?  Plays one clip at several loudness levels through the laptop speaker while the board listens and prints,
for each level, the mean band level and the band profile (overall level removed).  A clean chain keeps the profile and moves the level
with the volume; overload (clipping) flattens the profile and makes the level stop following the volume.

    python scripts/linearity_probe.py --port COM11 --clip fan_normal --levels -42,-36,-30,-24,-18,-12
"""
import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S, frontend as F              # noqa: E402
from faultmon.sources import BoardSource                             # noqa: E402
from faultmon.sources.audio import WavSource                         # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--port", default="COM11")
ap.add_argument("--clip", default="fan_normal")
ap.add_argument("--levels", default="-42,-36,-30,-24,-18,-12")
ap.add_argument("--secs", type=float, default=8.0)
ap.add_argument("--sine", type=float, default=0.0, help="play a sine of this frequency (Hz) instead of the clip")
a = ap.parse_args()
import sounddevice as sd                                            # noqa: E402
from scipy.signal import resample_poly                              # noqa: E402
from ouroboros.bundle import ModelBundle                            # noqa: E402

src = BoardSource(ModelBundle.load(FM_ROOT / "models" / "fault_v2_ssm.ouro"), port=a.port)
src.start()
frames, stop = [], threading.Event()


def reader():
    while not stop.is_set():
        ch = src.read(0.1)
        frames.extend(list(ch.frames))


th = threading.Thread(target=reader, daemon=True)
th.start()
if a.sine:
    t = np.arange(int(S.FS * a.secs)) / S.FS
    base = np.sin(2 * np.pi * a.sine * t).astype(np.float32)
else:
    base = WavSource.load(FM_ROOT / "demo_audio" / (a.clip + ".wav"))[:int(S.FS * a.secs)]
np.set_printoptions(linewidth=220, precision=1, suppress=True)
cen = F.band_centres_hz()
print("band centres Hz:", cen.round(0))
time.sleep(2)
nf = len(frames)
time.sleep(4)
floor = np.stack(frames[nf + 10:]).astype(float) * 0.4 - 100
print("room floor before playing: %.1f dB mean band level, profile:" % floor.mean(), floor.mean(0) - floor.mean())
try:
    for lv in [float(v) for v in a.levels.split(",")]:
        x = base * (10 ** (lv / 20) / (np.sqrt(np.mean(base ** 2)) + 1e-9))
        n0 = len(frames)
        sd.play(resample_poly(np.clip(x, -1, 1), 1000, 313).astype(np.float32), 48000)
        sd.wait()
        seg = np.stack(frames[n0 + 70:len(frames)]).astype(float) * 0.4 - 100
        print("played %4.0f dBFS rms | live mean band level %6.1f dB | profile:" % (lv, seg.mean()), seg.mean(0) - seg.mean())
        sd.play(np.zeros(48000 * 2, np.float32), 48000)
        sd.wait()
finally:
    stop.set()
    th.join(timeout=2)
    src.stop()
