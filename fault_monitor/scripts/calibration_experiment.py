"""Offline: how much does a per-band correction of the live frames (a 'calibration') help each model, with no retraining?

Test sets (all recorded by the board through the laptop speaker; none is used to fit the correction except where stated):
  real-val   held-out validation spans of data/real/laptop.npz (level -18 dBFS)
  demo -18   the demo files (test-split clips), first probe
  demo -24   the demo files at -24 dBFS, second probe
The correction e (16 values, dB) is subtracted from the live band levels before the window normalisation.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S, models_io                       # noqa: E402
from faultmon.data.real import load_real                                 # noqa: E402

EXP = {"none": 0}
for i, m in enumerate(S.MACHINES):
    EXP[m + "_normal"] = 1 + 2 * i
    EXP[m + "_fault"] = 2 + 2 * i


def expected(name):
    if name in EXP:
        return EXP[name]
    if name.endswith("_plus_speech"):
        return EXP[name[:-len("_plus_speech")]]
    return 0


def probe_windows(path, skip=int(7 * S.FS / S.HOP), stride=8):
    z = np.load(path, allow_pickle=False)
    fr, names, s0, s1 = z["frames"], z["span_names"], z["span_start"], z["span_end"]
    qs, ys = [], []
    for nm, a, b in zip(names, s0, s1):
        for e in range(a + skip + S.T, b + 1, stride):
            qs.append(fr[e - S.T:e])
            ys.append(expected(str(nm)))
    return np.stack(qs), np.array(ys)


def correct(q, e_db):
    """subtract the per-band response e (dB) from the live frames (q units are 0.4 dB), clip to the u8 range"""
    return np.clip(np.round(q.astype(np.float32) - (np.asarray(e_db, np.float32) / S.Q_STEP_DB)[None, None, :]), 0, S.Q_MAX).astype(np.uint8)


def acc(det, q, y, machine_only=False):
    p = np.concatenate([det.predict_probs(q[i:i + 128]) for i in range(0, len(q), 128)]).argmax(1)
    m = (y > 0) if machine_only else np.ones(len(y), bool)
    return 100.0 * float((p[m] == y[m]).mean())


if __name__ == "__main__":
    prof = np.load(FM_ROOT / "data" / "channel_profile.npz")
    resp = prof["resp_db"] - prof["resp_db"].mean()
    rv = load_real(FM_ROOT / "data" / "real" / "laptop.npz", "val", 8)
    sets = {"real-val (-18)": (rv["q"], rv["y"].astype(int))}
    for nm, f in (("demo -18", "probe.npz"), ("demo -24", "probe_m24.npz")):
        p = FM_ROOT / "results" / f
        if p.exists():
            sets[nm] = probe_windows(p)
    models = {}
    for tag, label in (("fault", "old"), ("fault_v2", "v2")):
        d, _ = models_io.load_all(tag)
        models["SSM " + label], models["CNN " + label] = d["ssm"], d["cnn"]
    corr = {"no correction": np.zeros(16), "full response": resp, "70% of response": 0.7 * resp, "flat-EQ (HF only -5dB)": np.concatenate([np.zeros(8), -5 * np.ones(8)])}
    print("response used (dB):", np.round(resp, 1))
    print("exact-class accuracy, all windows | machine windows only")
    for sn, (q, y) in sets.items():
        print("\n== %s: %d windows, %d machine" % (sn, len(q), int((y > 0).sum())))
        print("%-26s" % "" + "".join("%-18s" % m for m in models))
        for cn, e in corr.items():
            qq = correct(q, e) if np.any(e) else q
            print("%-26s" % cn + "".join("%5.1f | %5.1f     " % (acc(m, qq, y), acc(m, qq, y, True)) for m in models.values()))
