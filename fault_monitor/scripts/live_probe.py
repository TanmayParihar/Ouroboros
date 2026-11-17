"""Play the demo files through the laptop speakers while the Styx board listens; log what every detector says.

    python scripts/live_probe.py --port COM11 [--files fan_normal,fan_fault,...] [--gap 3] [--save results/probe.npz]

For each file: the decisions whose 6.5 s window lies inside the file (the first 7 s are skipped) are compared with the
expected class.  The raw frames are saved too: they are *real* microphone-chain data for retraining.
"""
import argparse
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S, models_io                       # noqa: E402
from faultmon.sources import BoardSource                                 # noqa: E402
from faultmon.sources.audio import WavSource                             # noqa: E402

EXPECT = {"none": 0}
for i, m in enumerate(S.MACHINES):
    EXPECT[m + "_normal"] = 1 + 2 * i
    EXPECT[m + "_fault"] = 2 + 2 * i
DEFAULT = ["silence", "fan_normal", "fan_fault", "pump_normal", "pump_fault", "slider_normal", "slider_fault", "valve_normal",
           "valve_fault", "speech", "human_sounds", "ambient", "other_machines", "fan_normal_plus_speech", "valve_fault_plus_speech"]


def expected(name):
    if name in EXPECT:
        return EXPECT[name]
    if name.endswith("_plus_speech"):
        return EXPECT[name[:-len("_plus_speech")]]
    return 0                                                             # silence, speech, human_sounds, ambient, other_machines


ap = argparse.ArgumentParser()
ap.add_argument("--port", default="COM11")
ap.add_argument("--files", default=",".join(DEFAULT))
ap.add_argument("--gap", type=float, default=3.0, help="seconds of silence between files")
ap.add_argument("--max-secs", type=float, default=20.0)
ap.add_argument("--volume", type=float, default=1.0, help="software gain on the played audio")
ap.add_argument("--model", default=str(FM_ROOT / "models" / "fault_v2_ssm.ouro"), help="bundle pushed to the board")
ap.add_argument("--old-tag", default="fault")
ap.add_argument("--new-tag", default="fault_v2")
ap.add_argument("--save", default=str(FM_ROOT / "results" / "probe.npz"))
a = ap.parse_args()

import sounddevice as sd                                                  # noqa: E402
from scipy.signal import resample_poly                                    # noqa: E402
from ouroboros.bundle import ModelBundle                                  # noqa: E402

old, _ = models_io.load_all(a.old_tag)
new, _ = models_io.load_all(a.new_tag)
dets = {}
for nm, d in (("SSM old", old.get("ssm")), ("CNN old", old.get("cnn")), ("SSM new", new.get("ssm")), ("CNN new", new.get("cnn")), ("rule new", new.get("rule"))):
    if d is not None:
        dets[nm] = d
print("detectors:", list(dets))
bundle = ModelBundle.load(Path(a.model))
src = BoardSource(bundle, port=a.port)
src.start()
print("board:", src.info, "(pushed)" if src.pushed else "")

frames, decs = [], []
stop = threading.Event()


def reader():
    while not stop.is_set():
        ch = src.read(0.1)
        if len(ch.frames):
            frames.extend(list(ch.frames))
        for d in ch.decisions:
            decs.append(d)


th = threading.Thread(target=reader, daemon=True)
th.start()


# exact rational ratio: 48000 / 15024 = 1000 / 313
def to48(x):
    return resample_poly(np.asarray(x, np.float32), 1000, 313).astype(np.float32)


spans = []
files = [f for f in a.files.split(",") if f]
time.sleep(2.0)
try:
    for name in files:
        if name == "silence":
            x = np.zeros(int(S.FS * 12), np.float32)
        else:
            x = WavSource.load(FM_ROOT / "demo_audio" / (name + ".wav"))[: int(a.max_secs * S.FS)]
        n0 = len(frames)
        print("playing %-26s expected %-14s ..." % (name, S.LABELS[expected(name)]), end="", flush=True)
        sd.play(to48(x) * a.volume, 48000)
        sd.wait()
        n1 = len(frames)
        print(" %d frames" % (n1 - n0))
        spans.append((name, n0, n1))
        sd.play(np.zeros(int(48000 * a.gap), np.float32), 48000)
        sd.wait()
finally:
    stop.set()
    th.join(timeout=2)
    src.stop()

fr = np.stack(frames)
print("\nframes %d, board decisions %d" % (len(fr), len(decs)))


def window(n):
    w = fr[max(0, n - S.T):n]
    return w if len(w) == S.T else np.tile(w, (S.T // len(w) + 1, 1))[:S.T]


skip = int(7.0 * S.FS / S.HOP)
rows = []
for name, n0, n1 in spans:
    exp = expected(name)
    sel = [d for d in decs if n0 + skip <= d.seq + 1 <= n1]
    if not sel:
        print("%-26s no decisions inside the file" % name)
        continue
    wins = np.stack([window(d.seq + 1) for d in sel])
    row = dict(name=name, exp=exp, n=len(sel), res={"BOARD": Counter(d.cls for d in sel)}, level=fr[n0:n1].astype(float).mean() * S.Q_STEP_DB - S.Q_OFFSET_DB)
    for nm, d in dets.items():
        row["res"][nm] = Counter(d.predict_probs(wins).argmax(1).tolist())
    rows.append(row)


def fmt(c, n):
    return " ".join("%s %d%%" % (S.LABELS[k], round(100 * v / n)) for k, v in c.most_common(1))


cols = ["BOARD"] + list(dets)
print("played at software gain %.2f (files are -18 dBFS RMS, so %.0f dBFS)" % (a.volume, -18 + 20 * np.log10(a.volume)))
print("%-24s %-13s %-7s | " % ("file", "expected", "dB") + " | ".join("%-17s" % c for c in cols))
tot = {c: 0 for c in cols}
cnt = 0
for r in rows:
    print("%-24s %-13s %-7.1f | " % (r["name"], S.LABELS[r["exp"]], r["level"]) + " | ".join("%-17s" % fmt(r["res"][c], r["n"]) for c in cols))
    cnt += r["n"]
    for c in cols:
        tot[c] += r["res"][c].get(r["exp"], 0)
print("share of decisions equal to the expected class: " + ", ".join("%s %.0f%%" % (c, 100.0 * v / max(cnt, 1)) for c, v in tot.items()))
# machine files only (the hard part)
mach = [r for r in rows if r["exp"] > 0]
mn = sum(r["n"] for r in mach)
print("machine files only:                              " + ", ".join("%s %.0f%%" % (c, 100.0 * sum(r["res"][c].get(r["exp"], 0) for r in mach) / max(mn, 1)) for c in cols))
Path(a.save).parent.mkdir(exist_ok=True)
np.savez_compressed(a.save, frames=fr, span_names=np.array([n for n, _, _ in spans]), span_start=np.array([s0 for _, s0, _ in spans]),
                    span_end=np.array([s1 for _, _, s1 in spans]), dec_seq=np.array([d.seq for d in decs]), dec_cls=np.array([d.cls for d in decs]))
print("saved", a.save)
