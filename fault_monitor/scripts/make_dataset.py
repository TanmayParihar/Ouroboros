"""Generate the training / validation / test windows (u8 log-mel frames) in parallel.

    python scripts/make_dataset.py --n-train 60000 --n-val 4000 --n-cond 120      # real data (needs build_cache.py)
    python scripts/make_dataset.py --synthetic --n-train 1500 --n-val 300 --n-cond 16   # pipeline smoke test only

Writes data/sets/{train,val,test}.npz (q, y, tag[, cond]).  ``--holdout-id 06`` makes a leave-one-id-out set
(machine id 06 appears only in the 'loid' test split and never in train/val) - written to data/sets/<prefix>*.npz.
"""
import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):      # one thread per worker: no oversubscription
    os.environ.setdefault(_v, "1")
import numpy as np                                                              # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                      # noqa: E402
from faultmon.data import CONDITIONS, WindowMaker            # noqa: E402
from faultmon.data.bank import RealBank, SyntheticBank       # noqa: E402

_G = {}


def _init(synthetic: bool, holdout):
    _G["bank"] = SyntheticBank() if synthetic else RealBank(holdout_id=holdout)


def _job(args):
    kind, split, seed, n, start = args
    wm = WindowMaker(_G["bank"], split, seed)
    conds = list(CONDITIONS)
    q = np.zeros((n, S.T, S.N_MELS), np.uint8)
    y = np.zeros(n, np.int8)
    tag, cond = [], []
    for i in range(n):
        if kind == "train":
            r = wm.sample_recipe()
            c = ""
        else:
            c = conds[(start + i) // _G["per"] % len(conds)]
            r = CONDITIONS[c](start + i, wm.rng)
        d = wm.make(r)
        q[i], y[i] = d["q"], d["y"]
        tag.append(d["tag"])
        cond.append(c)
    return q, y, tag, cond


def build(name, kind, split, total, seed, workers, synthetic, holdout, per=0, chunk=250):
    _G["per"] = per
    t0 = time.time()
    jobs = [(kind, split, seed * 100003 + k, min(chunk, total - k * chunk), k * chunk) for k in range((total + chunk - 1) // chunk)]
    qs, ys, tags, conds = [], [], [], []
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(synthetic, holdout)) as ex:
        for k, (q, y, tg, cd) in enumerate(ex.map(_job_wrapper, [(j, per) for j in jobs])):
            qs.append(q)
            ys.append(y)
            tags += tg
            conds += cd
            print("  %s: %d/%d windows  (%.0fs)" % (name, sum(len(a) for a in ys), total, time.time() - t0), flush=True)
    out = FM_ROOT / "data" / "sets"
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / (name + ".npz"), q=np.concatenate(qs), y=np.concatenate(ys), tag=np.array(tags), cond=np.array(conds))
    print("wrote %s  class counts %s" % (out / (name + ".npz"), np.bincount(np.concatenate(ys), minlength=S.NUM_CLASSES).tolist()))


def _job_wrapper(a):
    job, per = a
    _G["per"] = per
    return _job(job)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--n-train", type=int, default=60000)
    ap.add_argument("--n-val", type=int, default=4000)
    ap.add_argument("--n-cond", type=int, default=120, help="test windows per condition")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--holdout-id", default=None)
    ap.add_argument("--prefix", default="")
    ap.add_argument("--only", default="train,val,test")
    a = ap.parse_args()
    todo = a.only.split(",")
    if "train" in todo:
        build(a.prefix + "train", "train", "train", a.n_train, a.seed + 1, a.workers, a.synthetic, a.holdout_id)
    if "val" in todo:
        build(a.prefix + "val", "train", "val", a.n_val, a.seed + 2, a.workers, a.synthetic, a.holdout_id)
    if "test" in todo:
        split = "loid" if a.holdout_id else "test"
        build(a.prefix + "test", "cond", split, a.n_cond * len(CONDITIONS), a.seed + 3, a.workers, a.synthetic, a.holdout_id,
              per=a.n_cond, chunk=a.n_cond)
