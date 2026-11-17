"""Re-create the exact audio that scripts/record_chain.py played (its random generator is seeded, so the same spans come out in the
same order) and pair it with the frames the board recorded.  Used to measure what the real chain does to the sound.

    python scripts/replay_chain_audio.py [--real data/real/laptop.npz] [--seed 1] [--level-db -18] [--scale 1.0]
"""
import argparse
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from faultmon import FM_ROOT, spec as S                                   # noqa: E402


def replay(real=None, seed=1, level_db=-18.0, scale=1.0):
    """-> list of dict(name, cls, split, tag, audio (15024 Hz, as played before resampling), live (frames))"""
    real = real or str(FM_ROOT / "data" / "real" / "laptop.npz")
    src = (HERE / "record_chain.py").read_text(encoding="utf-8")
    head = src[:src.index("bundle = ModelBundle.load")]
    argv, sys.argv = sys.argv, ["record_chain.py", "--seed", str(seed), "--level-db", str(level_db), "--scale", str(scale)]
    g = {"__name__": "replay", "__file__": str(HERE / "record_chain.py")}
    try:
        exec(compile(head, "record_chain.py", "exec"), g)
    finally:
        sys.argv = argv
    spans, order, lvl = g["spans"], g["order"], g["lvl"]
    z = np.load(real, allow_pickle=False)
    out = []
    for n, i in enumerate(order):
        name, cls, split, tag, fn, sec = spans[i]
        x = fn()
        x = lvl(x) if np.any(x) else x
        assert str(z["name"][n]) == name and int(z["cls"][n]) == cls, "replay order differs at span %d" % n
        out.append(dict(name=name, cls=cls, split=split, tag=tag, audio=x, live=z["frames"][z["start"][n]:z["end"][n]]))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", default=None)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    r = replay(a.real, a.seed)
    for s in r[:5]:
        print("%-24s %5.1f s audio, %d live frames (%.1f s)" % (s["name"], len(s["audio"]) / S.FS, len(s["live"]), len(s["live"]) * S.HOP / S.FS))
    print("replayed %d spans consistently" % len(r))
