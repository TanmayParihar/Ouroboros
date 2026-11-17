"""Offline (no audio): score model sets on the recorded real-chain frames.

    python scripts/eval_real.py fault fault_v2 nm        # tags to compare

Sets: real-val (held-out spans of data/real/laptop.npz, -18 dBFS), demo -18 and demo -24 (the demo files = test-split clips, results/probe*.npz).
Exact-class accuracy over all windows | over the machine windows only.
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
from faultmon import FM_ROOT, models_io                                  # noqa: E402
from faultmon.data.real import load_real                                 # noqa: E402
from calibration_experiment import probe_windows, acc                    # noqa: E402

tags = sys.argv[1:] or ["fault", "fault_v2"]
rv = load_real(FM_ROOT / "data" / "real" / "laptop.npz", "val", 8)
sets = {"real-val (-18)": (rv["q"], rv["y"].astype(int))}
for nm, f in (("demo -18", "probe.npz"), ("demo -24", "probe_m24.npz")):
    p = FM_ROOT / "results" / f
    if p.exists():
        sets[nm] = probe_windows(p)
models = {}
for t in tags:
    d, _ = models_io.load_all(t)
    for k in ("ssm", "cnn", "cnn_large"):
        if k in d:
            models["%s %s" % (k.upper().replace("_", "-"), t)] = d[k]
print("exact-class accuracy %: all windows | machine windows only")
print("%-24s" % "model" + "".join("%-22s" % n for n in sets))
for mn, m in models.items():
    print("%-24s" % mn + "".join("%5.1f | %5.1f         " % (acc(m, q, y), acc(m, q, y, True)) for q, y in sets.values()))
