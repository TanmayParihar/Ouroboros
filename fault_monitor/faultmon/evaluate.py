"""Evaluate any detector on the condition grid (same windows for every detector).

Machine conditions (a machine plays, possibly with voices / noise on top) must be classified as the right
(machine, normal|fault) class; non-machine conditions (speech, other human sounds, ambient, other machines,
silence) must stay at class 0 ("no machine"): any other answer is a *false activation*.
"""
from __future__ import annotations

import time
from typing import Dict, List

import numpy as np

from . import spec as S
from .data.mixer import CONDITIONS
from .detectors.base import Detector


def machine_of(k: np.ndarray) -> np.ndarray:
    return np.where(k > 0, (k - 1) // 2, -1)


def fault_of(k: np.ndarray) -> np.ndarray:
    return (k > 0) & ((k - 1) % 2 == 1)


def score(pred: np.ndarray, test: Dict[str, np.ndarray]) -> Dict:
    y, cond = test["y"], test["cond"]
    active = y > 0
    rows = {}
    for c in CONDITIONS:
        m = cond == c
        if not m.any():
            continue
        p, t = pred[m], y[m]
        if t[0] > 0 or active[m].any():
            rows[c] = dict(n=int(m.sum()), acc=float((p == t).mean()), machine_acc=float((machine_of(p) == machine_of(t)).mean()),
                           activated=float((p > 0).mean()), kind="machine")
        else:
            rows[c] = dict(n=int(m.sum()), acc=float((p == 0).mean()), false_activation=float((p > 0).mean()), kind="none")
    clean = cond == "machine"
    tf, tn = clean & fault_of(y), clean & ~fault_of(y) & active
    summary = dict(
        acc_machine=rows["machine"]["acc"] if "machine" in rows else float("nan"),
        acc_with_noise=float(np.mean([r["acc"] for k, r in rows.items() if r["kind"] == "machine" and k != "machine"] or [np.nan])),
        acc_with_speech=float(np.mean([r["acc"] for k, r in rows.items() if k.startswith("machine+speech")] or [np.nan])),
        false_activation=float(np.mean([r["false_activation"] for r in rows.values() if r["kind"] == "none"] or [np.nan])),
        fault_recall=float((pred[tf] == y[tf]).mean()) if tf.any() else float("nan"),
        fault_false_alarm=float(fault_of(pred[tn]).mean()) if tn.any() else float("nan"),
        machine_type_acc=float((machine_of(pred[active]) == machine_of(y[active])).mean()) if active.any() else float("nan"))
    return dict(rows=rows, summary=summary)


def run(det: Detector, test: Dict[str, np.ndarray], batch: int = 128) -> Dict:
    q = test["q"]
    t0 = time.perf_counter()
    probs = np.concatenate([det.predict_probs(q[i:i + batch]) for i in range(0, len(q), batch)])
    dt = time.perf_counter() - t0
    out = score(probs.argmax(1), test)
    out["pred"] = probs.argmax(1)
    out["ms_per_window"] = dt / len(q) * 1000.0
    out["info"] = det.info()
    return out


def table(results: Dict[str, Dict]) -> str:
    names = list(results)
    conds = [c for c in CONDITIONS if c in next(iter(results.values()))["rows"]]
    L: List[str] = []
    L.append("| condition (expected) | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for c in conds:
        kind = next(iter(results.values()))["rows"][c]["kind"]
        exp = "machine class" if kind == "machine" else "no machine"
        L.append("| %s (%s) | " % (c, exp) + " | ".join("%.1f%%" % (100 * results[n]["rows"][c]["acc"]) for n in names) + " |")
    L.append("")
    keys = [("acc_machine", "machine alone: exact class"), ("acc_with_noise", "machine + voices/noise: exact class (mean)"),
            ("acc_with_speech", "machine + speech: exact class (mean)"), ("false_activation", "false activation on non-machine sounds"),
            ("fault_recall", "fault recall (machine alone)"), ("fault_false_alarm", "false fault alarm (normal machine)"),
            ("machine_type_acc", "machine type correct")]
    L.append("| summary | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for k, d in keys:
        L.append("| %s | " % d + " | ".join("%.1f%%" % (100 * results[n]["summary"][k]) for n in names) + " |")
    L.append("| params | " + " | ".join(str(results[n]["info"].get("params", "-")) for n in names) + " |")
    L.append("| ms per window (this PC) | " + " | ".join("%.2f" % results[n]["ms_per_window"] for n in names) + " |")
    return "\n".join(L)


def real_report(dets: Dict[str, Detector], rv: Dict[str, np.ndarray], batch: int = 128) -> str:
    """Exact-class accuracy per recorded kind on windows from the REAL chain (held-out clips played through the speaker)."""
    tags = sorted(set(rv["tag"].tolist()))
    pred = {n: np.concatenate([d.predict_probs(rv["q"][i:i + batch]) for i in range(0, len(rv["q"]), batch)]).argmax(1) for n, d in dets.items()}
    L = ["Real-chain validation (held-out clips played through the speaker, recorded by the board): exact-class accuracy", "",
         "| recorded kind | windows | " + " | ".join(dets) + " |", "|---|---|" + "---|" * len(dets)]
    for t in tags + ["ALL"]:
        m = np.ones(len(rv["y"]), bool) if t == "ALL" else rv["tag"] == t
        L.append("| %s | %d | " % (t, m.sum()) + " | ".join("%.1f%%" % (100 * float((pred[n][m] == rv["y"][m]).mean())) for n in dets) + " |")
    return chr(10).join(L)
