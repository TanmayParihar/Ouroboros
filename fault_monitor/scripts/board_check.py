"""Check the fault-monitor firmware on the board: microphone, frame stream, decisions vs the bit-exact simulator.

    python scripts/board_check.py --model models/fault_ssm.ouro [--port COM11|auto] [--secs 15]

Starts the MIC stream (pushing the model with LOADW if the board holds another one), listens for --secs seconds and
reports: frame rate (= the real sample rate of the PL: 29.3 frames/s at 15.024 kHz), mic level and health (XADC alive,
FIFO overruns), and for every decision the board made: does the simulator, given the same frames, say the same thing?
Exit code 0 = stream healthy and decisions agree (>= 95 %).
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                      # noqa: E402
from faultmon.sources import BoardSource                     # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--model", default=str(FM_ROOT / "models" / "fault_ssm.ouro"))
ap.add_argument("--port", default="auto")
ap.add_argument("--secs", type=float, default=15.0)
a = ap.parse_args()

bundle = None
mp = Path(a.model)
if mp.exists():
    from ouroboros.bundle import ModelBundle
    bundle = ModelBundle.load(mp)
else:
    print("NOTE: %s not found - checking the stream only (no model push, no simulator comparison)" % mp)

src = BoardSource(bundle=bundle, port=a.port, log=lambda s: print("   board:", s))
print("connecting ...")
try:
    src.start()
except Exception as e:                                        # noqa: BLE001
    raise SystemExit("FAILED to start the stream: %s" % e)
print("board INFO: %s%s" % (src.info, "  (model pushed)" if src.pushed else ""))

frames, decs, healths, texts, perfs = [], [], [], [], []
t0 = time.time()
t_first = None
try:
    while time.time() - t0 < a.secs:
        ch = src.read(0.2)
        if len(ch.frames) and t_first is None:
            t_first = time.time()
        frames += list(ch.frames)
        decs += ch.decisions
        texts += ch.text
        if ch.health:
            healths.append(ch.health)
        if ch.perf:
            perfs.append(ch.perf)
finally:
    src.stop()

ok = True


def check(cond, msg):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    ok = ok and bool(cond)


for t in texts:
    if t.startswith("E:"):
        print("  board says:", t)
check(len(frames) > 0, "frames received: %d" % len(frames))
if frames:
    el = time.time() - t_first
    fps = len(frames) / max(el, 1e-9)
    fs = fps * S.HOP
    check(abs(fs / S.FS - 1) < 0.03, "frame rate %.2f/s -> PL sample rate %.0f Hz (nominal %d Hz; spec.FS assumes it, +-3%% is fine)" % (fps, fs, S.FS))
    q = np.stack(frames).astype(float)
    print("  mic level: mean q %.1f (%.1f dB re full scale), temporal std %.1f q-units" % (q.mean(), q.mean() * S.Q_STEP_DB - S.Q_OFFSET_DB, q.mean(0).std()))
    check(q.std() > 1.0, "the stream varies (a dead mic would give a constant)")
if healths:
    last = healths[-1]
    check(last[1] == 0, "FIFO overruns: %d (peak fill %d of 4096)" % (last[1], last[2]))
    if len(last) > 3:
        check(last[3] == 1, "XADC alive")
check(len(decs) >= 2, "board decisions: %d" % len(decs))
if decs:
    print("  board decision time: %.1f ms avg (%s)" % (np.mean([d.us for d in decs]) / 1000.0, ", ".join("%s" % S.LABELS[d.cls] for d in decs[:6])))
if decs and bundle is not None and frames:
    from faultmon.detectors import SsmDetector
    det = SsmDetector(bundle)
    agree, worst = 0, 0.0
    allf = np.stack(frames)
    for d in decs:
        n = min(len(allf), d.seq + 1)
        w = allf[max(0, n - S.T):n]
        if len(w) < S.T:
            w = np.tile(w, (S.T // len(w) + 1, 1))[:S.T]
        p = det.predict_probs(w[None])[0]
        agree += int(p.argmax() == d.cls)
        worst = max(worst, float(np.abs(p - d.probs).max()))
    check(agree >= 0.95 * len(decs), "board vs simulator class agreement %d/%d, worst probability difference %.4f" % (agree, len(decs), worst))
print("\nRESULT: " + ("OK" if ok else "PROBLEMS - see the FAIL lines above"))
sys.exit(0 if ok else 1)
