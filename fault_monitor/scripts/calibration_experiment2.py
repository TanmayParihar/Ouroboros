"""Offline (no audio): power-domain calibration  P_clean = max(P_live - floor, k * P_live) / gain  per mel band.

floor  = mean band power of the recorded silence spans            (needs only a few seconds of room tone)
gain   = mean (live - floor) power / mean clean power per band     (needs a reference sound whose clean spectrum is known)
Both are fitted on the TRAIN spans of data/real/laptop.npz and applied to unseen windows (real-val spans and the demo files).
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
from faultmon import FM_ROOT, spec as S, frontend as F, models_io             # noqa: E402
from faultmon.data.real import load_real                                      # noqa: E402
from calibration_experiment import probe_windows, acc                         # noqa: E402
from replay_chain_audio import replay                                         # noqa: E402


def to_pow(q):
    return 10.0 ** ((q.astype(np.float64) * S.Q_STEP_DB - S.Q_OFFSET_DB) / 10.0)


def from_pow(p):
    return np.clip(np.round((10.0 * np.log10(np.maximum(p, 1e-12)) + S.Q_OFFSET_DB) / S.Q_STEP_DB), 0, S.Q_MAX).astype(np.uint8)


def fit(spans):
    sil = [to_pow(s["live"][45:]).mean(0) for s in spans if s["tag"] == "silence" and s["split"] == "train"]
    floor = np.mean(sil, axis=0)
    g = []
    for s in spans:
        if s["tag"] == "silence" or s["split"] != "train":
            continue
        pl = to_pow(s["live"][45:]).mean(0)
        pc = to_pow(F.waveform_to_q(s["audio"])).mean(0)
        g.append(np.log(np.maximum(pl - floor, 0.05 * pl) / pc))
    g = np.mean(g, axis=0)
    return floor, np.exp(g - g.mean())              # gain normalised: only the shape matters (the window normalisation removes the level)


def apply(q, floor, gain, k=0.1, alpha=1.0):
    p = to_pow(q)
    pc = np.maximum(p - alpha * floor, k * p) / gain
    return from_pow(pc)


if __name__ == "__main__":
    spans = replay()
    floor, gain = fit(spans)
    np.set_printoptions(linewidth=200, precision=1, suppress=True)
    print("floor level per band (dB):", 10 * np.log10(floor))
    print("gain shape per band (dB) :", 10 * np.log10(gain))
    rv = load_real(FM_ROOT / "data" / "real" / "laptop.npz", "val", 8)
    sets = {"real-val (-18)": (rv["q"], rv["y"].astype(int))}
    for nm, f in (("demo -18", "probe.npz"), ("demo -24", "probe_m24.npz")):
        sets[nm] = probe_windows(FM_ROOT / "results" / f)
    models = {}
    for tag, label in (("fault", "old"), ("fault_v2", "v2")):
        d, _ = models_io.load_all(tag)
        models["SSM " + label], models["CNN " + label] = d["ssm"], d["cnn"]
    variants = {"none": None, "gain only": (np.zeros(16), gain, 0.1, 0.0), "floor only": (floor, np.ones(16), 0.1, 1.0),
                "floor+gain": (floor, gain, 0.1, 1.0), "floor(0.7)+gain": (floor, gain, 0.1, 0.7), "floor+gain k=0.3": (floor, gain, 0.3, 1.0)}
    print("exact-class accuracy: all windows | machine windows only")
    for sn, (q, y) in sets.items():
        print("\n== %s: %d windows, %d machine" % (sn, len(q), int((y > 0).sum())))
        print("%-20s" % "" + "".join("%-17s" % m for m in models))
        for vn, v in variants.items():
            qq = q if v is None else apply(q, *v)
            print("%-20s" % vn + "".join("%5.1f | %5.1f    " % (acc(m, qq, y), acc(m, qq, y, True)) for m in models.values()))
