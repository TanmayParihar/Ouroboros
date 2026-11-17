"""Train / calibrate all three detectors on data/sets and compare them on the test condition grid.

    python scripts/train_all.py                          # full schedule (about 30 min on an RTX 4070)
    python scripts/train_all.py --quick                  # tiny schedule (smoke test)
    python scripts/train_all.py --only rule,cnn          # a subset (ssm needs the GPU for training)

Outputs: models/fault_ssm.ouro, models/fault_cnn.pt, models/fault_cnn_large.pt, models/fault_rule.json,
         results/compare_<prefix>.md / .json
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                                     # noqa: E402
from faultmon import train as T, evaluate as E                              # noqa: E402
from faultmon.detectors import (CnnDetector, RuleDetector, SsmDetector, matched_cnn, cnn_large,   # noqa: E402
                                build_mamba)

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--prefix", default="", help="data/sets prefix (e.g. 'loid_')")
ap.add_argument("--tag", default="fault", help="name for the saved models")
ap.add_argument("--only", default="rule,cnn,ssm")
ap.add_argument("--quick", action="store_true")
ap.add_argument("--d-model", type=int, default=64)
ap.add_argument("--layers", type=int, default=2)
ap.add_argument("--pool", default="mean", choices=["mean", "last"])
ap.add_argument("--epochs-float", type=int, default=20)
ap.add_argument("--epochs-hwaware", type=int, default=10)
ap.add_argument("--epochs-qat", type=int, default=6)
ap.add_argument("--epochs-cnn", type=int, default=30)
ap.add_argument("--real", default=None, help="chain recording(s) from record_chain.py, comma separated: real windows are mixed into training")
ap.add_argument("--real-share", type=float, default=0.25, help="share of real-chain windows in the training set")
ap.add_argument("--real-stride", type=int, default=4)
a = ap.parse_args()
if a.quick:
    a.epochs_float, a.epochs_hwaware, a.epochs_qat, a.epochs_cnn = 2, 1, 1, 2
device = "cuda" if torch.cuda.is_available() else "cpu"
out = FM_ROOT
only = a.only.split(",")
log = lambda s: print(s, flush=True)

tr, va, te = T.load_set(a.prefix + "train"), T.load_set(a.prefix + "val"), T.load_set(a.prefix + "test")
real_val = None
if a.real:
    from faultmon.data.real import load_real
    paths = a.real.split(",")
    rt = [load_real(p_, "train", a.real_stride) for p_ in paths]
    rv = [load_real(p_, "val", 8) for p_ in paths]
    rq, ry, rtag = (np.concatenate([r[k] for r in rt]) for k in ("q", "y", "tag"))
    real_val = dict(q=np.concatenate([r["q"] for r in rv]), y=np.concatenate([r["y"] for r in rv]), tag=np.concatenate([r["tag"] for r in rv]))
    n_sim = len(tr["q"])
    rep = max(1, int(round(n_sim * a.real_share / (1 - a.real_share) / max(len(rq), 1))))
    log("real chain: %d train windows x%d, %d validation windows (%s)" % (len(rq), rep, len(real_val["q"]), a.real))
    tr = dict(q=np.concatenate([tr["q"]] + [rq] * rep), y=np.concatenate([tr["y"]] + [ry] * rep),
              tag=np.concatenate([tr["tag"]] + [rtag] * rep))
log("train %d | val %d | test %d windows | device %s" % (len(tr["q"]), len(va["q"]), len(te["q"]), device))
results = {}

if "rule" in only:
    t0 = time.time()
    rule = RuleDetector.calibrate(tr["q"], tr["y"].astype(int), tr["tag"])
    (out / "models").mkdir(exist_ok=True)
    rule.save(out / "models" / (a.tag + "_rule.json"))
    results["Rule-based"] = E.run(rule, te)
    log("rule-based calibrated in %.1fs: machine %.3f  false-activation %.3f" % (
        time.time() - t0, results["Rule-based"]["summary"]["acc_machine"], results["Rule-based"]["summary"]["false_activation"]))

mean, std = T.input_stats(tr["q"])
if "ssm" in only:
    cfg = T.MambaCfg(name=a.tag + "_ssm", d_model=a.d_model, n_layers=a.layers, pool=a.pool, epochs_float=a.epochs_float,
                     epochs_hwaware=a.epochs_hwaware, epochs_qat=a.epochs_qat)
    r = T.train_mamba(cfg, tr["q"], tr["y"].astype(int), va["q"], va["y"].astype(int), out, log, device)
    det = SsmDetector.load(Path(r["export"]["path"]), "hw", "SSM (Mamba, FPGA)")
    results["SSM (Mamba)"] = E.run(det, te, batch=64)
    ssm_params = r["params"]
else:
    ssm_params = build_mamba(a.d_model, a.layers, a.pool).count_params()

if "cnn" in only:
    for nm, model in (("CNN (matched)", matched_cnn(ssm_params)), ("CNN (4x larger)", cnn_large())):
        log("== %s: %d params" % (nm, model.count_params()))
        ck = out / "checkpoints" / (a.tag + "_cnn")
        ck.mkdir(parents=True, exist_ok=True)
        T.fit(model, tr["q"], tr["y"].astype(int), va["q"], va["y"].astype(int), mean, std,
              T.FitCfg(a.epochs_cnn, 3e-3, 128), device, log, ck, tag=nm.split()[1].strip("()"))
        model.cpu().eval()
        fname = a.tag + ("_cnn.pt" if "matched" in nm else "_cnn_large.pt")
        CnnDetector.save(model, mean, std, out / "models" / fname)
        results[nm] = E.run(CnnDetector(model, mean, std, name=nm), te)

(out / "results").mkdir(exist_ok=True)
md = E.table(results)
if real_val is not None and len(real_val["q"]):
    dets = {}
    if "rule" in only:
        dets["Rule-based"] = rule
    if "ssm" in only:
        dets["SSM (Mamba)"] = det
    if "cnn" in only:
        dets["CNN (matched)"] = CnnDetector.load(out / "models" / (a.tag + "_cnn.pt"))
    md += chr(10) * 2 + E.real_report(dets, real_val)
(out / "results" / ("compare_%s%s.md" % (a.prefix, a.tag))).write_text(md, encoding="utf-8")
(out / "results" / ("compare_%s%s.json" % (a.prefix, a.tag))).write_text(json.dumps(
    {k: dict(rows=v["rows"], summary=v["summary"], ms_per_window=v["ms_per_window"], info=v["info"]) for k, v in results.items()}, indent=2))
log("\n" + md)
