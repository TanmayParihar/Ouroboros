"""Record the REAL acoustic chain: play labelled training-split audio through the laptop speakers while the Styx board
listens (MAX9814 -> XADC -> ARM front end) and store the frames.  This is the data the simulated channel can only guess at.

    python scripts/record_chain.py --port COM11 --out data/real/laptop.npz [--minutes 22] [--level-db -18]

Only the 'train' and 'val' splits are played, never the 'test' split that demo_audio/ is made of, so the demo files stay a
fair held-out test of the real chain.  The result is a set of labelled spans (one class each) from which
faultmon.data.real builds decision windows for fine-tuning.  Takes about 22 minutes (it is loud: pick a good moment).
"""
import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                               # noqa: E402
from faultmon.data.bank import RealBank                               # noqa: E402
from faultmon.sources import BoardSource                              # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--port", default="COM11")
ap.add_argument("--out", default=str(FM_ROOT / "data" / "real" / "laptop.npz"))
ap.add_argument("--level-db", type=float, default=-18.0, help="RMS of each played span, dB re full scale")
ap.add_argument("--scale", type=float, default=1.0, help="multiply all durations (0.5 = a quick 11-minute pass)")
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--crop-sec", type=float, default=5.0, help="machine spans are built from crops of this length of many different clips")
ap.add_argument("--max-floor-db", type=float, default=-46.5, help="abort if the room is louder than this before starting")
ap.add_argument("--min-level-db", type=float, default=-32.0, help="abort if a played fan clip is quieter than this at the mic (raise the volume)")
ap.add_argument("--model", default=str(FM_ROOT / "models" / "fault_ssm.ouro"))
a = ap.parse_args()

import sounddevice as sd                                              # noqa: E402
from scipy.signal import resample_poly                                # noqa: E402
from ouroboros.bundle import ModelBundle                              # noqa: E402

rng = np.random.default_rng(a.seed)
bank = RealBank()
NS = lambda sec: int(sec * S.FS)                                      # noqa: E731


def lvl(x, db=a.level_db):
    x = np.asarray(x, np.float32)
    return np.clip(x * (10 ** (db / 20) / (np.sqrt(np.mean(x ** 2)) + 1e-9)), -0.98, 0.98)


def machine_span(m, fault, split, sec):
    items = bank.machine_items(m, fault, split)
    out, n = [], 0
    while n < NS(sec):                                         # random crops of many different clips (more variety per second)
        w = bank.mach[m].wave(items[int(rng.integers(len(items)))])
        c = NS(a.crop_sec)
        if len(w) > c:
            i0 = int(rng.integers(0, len(w) - c + 1))
            w = w[i0:i0 + c]
        out.append(w)
        n += len(w)
    return np.concatenate(out)[:NS(sec)]


def speech_span(split, sec):
    items = bank.speech_items(split)
    out, n = [], 0
    while n < NS(sec):
        w = bank.sp.wave(items[int(rng.integers(len(items)))])
        out += [w, np.zeros(NS(0.3), np.float32)]
        n += len(w) + NS(0.3)
    return np.concatenate(out)[:NS(sec)]


def esc_span(group, split, sec):
    items = bank.noise_items(group, split)
    out, n = [], 0
    while n < NS(sec):
        w = bank.esc.wave(items[int(rng.integers(len(items)))])
        out += [w, np.zeros(NS(0.2), np.float32)]
        n += len(w) + NS(0.2)
    return np.concatenate(out)[:NS(sec)]


# (name, class, split, tag, audio factory, seconds)
spans = []
k = a.scale
for mi, m in enumerate(S.MACHINES):
    for fault in (False, True):
        cls = 1 + 2 * mi + int(fault)
        nm = "%s %s" % (m, "fault" if fault else "normal")
        spans.append((nm, cls, "train", "machine", lambda m=m, f=fault: machine_span(m, f, "train", 80 * k), 80 * k))
        spans.append((nm, cls, "val", "machine", lambda m=m, f=fault: machine_span(m, f, "val", 25 * k), 25 * k))
for tag, fn, tr, va in (("speech", lambda sp, s: speech_span(sp, s), 100, 30), ("human", lambda sp, s: esc_span("human", sp, s), 80, 25),
                        ("ambient", lambda sp, s: esc_span("ambient", sp, s), 80, 25), ("foreign", lambda sp, s: esc_span("foreign", sp, s), 80, 25)):
    spans.append((tag, 0, "train", tag, lambda fn=fn, tr=tr: fn("train", tr * k), tr * k))
    spans.append((tag, 0, "val", tag, lambda fn=fn, va=va: fn("val", va * k), va * k))
spans.append(("silence", 0, "train", "silence", lambda: np.zeros(NS(40 * k), np.float32), 40 * k))
spans.append(("silence", 0, "val", "silence", lambda: np.zeros(NS(12 * k), np.float32), 12 * k))
for mi, (m, fault) in enumerate((("fan", False), ("pump", True), ("slider", False), ("valve", True))):    # voices over a machine
    def mk(m=m, fault=fault):
        mw = machine_span(m, fault, "train", 25 * k)
        sp = speech_span("train", 25 * k)
        sp = sp * (np.sqrt(np.mean(mw ** 2)) / (np.sqrt(np.mean(sp ** 2)) + 1e-9) * 10 ** (-10 / 20))
        return mw + sp[:len(mw)]
    spans.append(("%s %s + speech" % (m, "fault" if fault else "normal"), 1 + 2 * S.MACHINES.index(m) + int(fault), "train", "machine+speech",
                  mk, 25 * k))
order = rng.permutation(len(spans))
total = sum(spans[i][5] + 3 for i in order)
print("%d spans, about %.0f minutes" % (len(spans), total / 60))

bundle = ModelBundle.load(Path(a.model))
src = BoardSource(bundle, port=a.port)
src.start()
print("board:", src.info)
frames = []
stop = threading.Event()


def reader():
    while not stop.is_set():
        ch = src.read(0.1)
        if len(ch.frames):
            frames.extend(list(ch.frames))


th = threading.Thread(target=reader, daemon=True)
th.start()
rec = []
gaps = []
t0 = time.time()


def level_of(n0, n1):
    seg = np.stack(frames[n0:n1]).astype(float) * S.Q_STEP_DB - S.Q_OFFSET_DB
    return float(seg.mean())


try:
    time.sleep(2.0)
    # ---- precheck 1: is the room quiet?   precheck 2: is the volume high enough?
    print("QUIET PLEASE: checking the room for 6 s ...", flush=True)
    n0 = len(frames)
    time.sleep(6.0)
    floor = level_of(n0 + 40, len(frames))
    print("   room floor %.1f dB (a quiet room gives about -50)" % floor)
    if floor > a.max_floor_db:
        raise SystemExit("ABORT: the room is too noisy right now (%.1f dB > %.1f dB). Wait for silence and run again." % (floor, a.max_floor_db))
    probe = lvl(machine_span("fan", False, "train", 8.0))
    n0 = len(frames)
    sd.play(resample_poly(probe, 1000, 313).astype(np.float32), 48000)
    sd.wait()
    lv = level_of(n0 + 90, len(frames))
    print("   a fan clip at this volume reaches %.1f dB at the mic (needs > %.1f)" % (lv, a.min_level_db))
    if lv < a.min_level_db:
        raise SystemExit("ABORT: the laptop volume is too low (%.1f dB). Raise it so the fan clip reaches about -25 dB, then run again." % lv)
    sd.play(np.zeros(48000 * 3, np.float32), 48000)
    sd.wait()
    for n, i in enumerate(order):
        name, cls, split, tag, fn, sec = spans[i]
        x = fn()
        x = lvl(x) if np.any(x) else x
        y = resample_poly(x, 1000, 313).astype(np.float32)
        n0 = len(frames)
        print("[%3d/%d] %5.1f min  %-28s %-5s %.0fs" % (n + 1, len(spans), (time.time() - t0) / 60, name, split, len(x) / S.FS), flush=True)
        sd.play(y, 48000)
        sd.wait()
        rec.append((name, cls, split, tag, n0, len(frames)))
        sd.play(np.zeros(48000 * 3, np.float32), 48000)
        sd.wait()
        g1 = len(frames)
        gaps.append(level_of(g1 - 45, g1))                      # the last 1.5 s of the 3 s pause: the room, nothing playing
finally:
    stop.set()
    th.join(timeout=2)
    src.stop()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    if frames and rec:
        np.savez_compressed(a.out, frames=np.stack(frames), name=np.array([r[0] for r in rec]), cls=np.array([r[1] for r in rec]),
                            split=np.array([r[2] for r in rec]), tag=np.array([r[3] for r in rec]),
                            start=np.array([r[4] for r in rec]), end=np.array([r[5] for r in rec]),
                            level_db=a.level_db, gap_db=np.array(gaps))
        print("saved %s: %d frames, %d spans" % (a.out, len(frames), len(rec)))
        g = np.array(gaps)
        if len(g):
            bad = [rec[i][0] + " (" + rec[i][2] + ")" for i in range(len(g)) if g[i] > np.median(g) + 4.0]
            print("pause-level check: median %.1f dB; spans followed by a noisy pause (possible disturbance): %s" % (np.median(g), bad or "none"))
