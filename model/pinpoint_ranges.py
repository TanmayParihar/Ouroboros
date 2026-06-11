#!/usr/bin/env python3
"""
pinpoint_ranges.py — measure dynamic ranges of x, h, y in the SSM, then test
whether finer fixed-point formats for the datapath recover accuracy.

Variants quantize x, h, AND y to the given format (params stay Q2.14->float,
softplus/exp stay float — LUTs were shown to be a non-issue):
  fmt_q412 : 1/4096 grid,  clip [-8, 8)     (current hardware)
  fmt_q214 : 1/16384 grid, clip [-2, 2)
  fmt_q115 : 1/32768 grid, clip [-1, 1)
"""

import argparse
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model import SSMKernel  # noqa: E402
from pinpoint_accuracy import load_model, get_demo_and_test_images, evaluate  # noqa: E402

STATS = {}


def make_forward(fmt, collect=False):
    if fmt == "float":
        scale, lo, hi = None, None, None
    else:
        scale, lo, hi = {"fmt_q412": (4096.0, -8.0, 8.0 - 1 / 4096),
                         "fmt_q214": (16384.0, -2.0, 2.0 - 1 / 16384),
                         "fmt_q115": (32768.0, -1.0, 1.0 - 1 / 32768)}[fmt]

    def q(v):
        if scale is None:
            return v
        return np.clip(np.round(v * scale) / scale, lo, hi)

    def fwd(self, x):
        A_f = (-torch.exp(self.A_log)).detach().cpu().numpy().astype(np.float64)
        B_f = self.B.detach().cpu().numpy().astype(np.float64)
        C_f = self.C_eff.detach().cpu().numpy().astype(np.float64)

        xn = x.detach().cpu().numpy().astype(np.float64)
        xn = q(xn)
        Bb, L, D = xn.shape
        h = np.zeros((Bb, D))
        ys = np.zeros((Bb, L, D))
        hs = []
        for t in range(L):
            xt = xn[:, t, :]
            delta = np.log1p(np.exp(xt))
            a_bar = np.exp(A_f * delta)
            b_bar = delta * B_f
            h = q(a_bar * h + b_bar * xt)
            y = q(C_f * h)
            ys[:, t, :] = y
            if collect:
                hs.append(h.copy())
        if collect:
            key = id(self)
            STATS.setdefault(key, []).append(
                (np.abs(xn), np.abs(np.array(hs)), np.abs(ys)))
        return torch.from_numpy(ys.astype(np.float32))
    return fwd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="./checkpoints/best.pt")
    ap.add_argument("--n-test", type=int, default=100)
    args = ap.parse_args()

    model, mean, std = load_model(args.ckpt)
    x, labels, n_demo = get_demo_and_test_images(args.n_test)
    x_norm = (x - mean) / std

    orig = SSMKernel.forward

    # --- range measurement pass (float) ---
    SSMKernel.forward = make_forward("float", collect=True)
    with torch.no_grad():
        model(x_norm)
    print("=== dynamic ranges (abs values, float pipeline) ===")
    for li, layer in enumerate(model.layers):
        runs = STATS.get(id(layer.ssm), [])
        ax = np.concatenate([r[0].ravel() for r in runs])
        ah = np.concatenate([r[1].ravel() for r in runs])
        ay = np.concatenate([r[2].ravel() for r in runs])
        for name, v in (("x", ax), ("h", ah), ("y", ay)):
            print(f" layer {li} |{name}|: median={np.median(v):.5f}  "
                  f"p99={np.percentile(v, 99):.5f}  max={v.max():.5f}")

    # --- accuracy under candidate formats ---
    evaluate(model, x_norm, labels, n_demo, "float")
    for fmt in ("fmt_q412", "fmt_q214", "fmt_q115"):
        SSMKernel.forward = make_forward(fmt)
        evaluate(model, x_norm, labels, n_demo, fmt)

    SSMKernel.forward = orig


if __name__ == "__main__":
    main()
