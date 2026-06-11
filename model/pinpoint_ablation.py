#!/usr/bin/env python3
"""
pinpoint_ablation.py — which single quantization step destroys accuracy?

Each variant quantizes exactly ONE thing, everything else stays float:
  q_params : A,B,C -> Q2.14 (clipped to [-2,2)) -> Q4.12
  q_x      : input tokens -> Q4.12
  q_y      : output y -> Q4.12
  q_h      : hidden state h -> Q4.12 every step
  q_all    : everything (sanity check, should be ~= hw_nolut)

Also prints the raw float ranges of A, B, C per layer to expose Q2.14 clipping.
"""

import argparse
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model import VisionMamba, SSMKernel  # noqa: E402
from pinpoint_accuracy import load_model, get_demo_and_test_images, evaluate  # noqa: E402


def q412(v):
    return np.clip(np.round(v * 4096), -32768, 32767) / 4096.0


def q214_then_q412(v):
    q = np.clip(np.round(v * 16384), -32768, 32767).astype(np.int64)
    return (q >> 2) / 4096.0


def make_forward(variant):
    def fwd(self, x):
        A_f = (-torch.exp(self.A_log)).detach().cpu().numpy().astype(np.float64)
        B_f = self.B.detach().cpu().numpy().astype(np.float64)
        C_f = self.C_eff.detach().cpu().numpy().astype(np.float64)

        if variant in ("q_params", "q_all"):
            A_f = q214_then_q412(A_f)
            B_f = q214_then_q412(B_f)
            C_f = q214_then_q412(C_f)

        xn = x.detach().cpu().numpy().astype(np.float64)
        if variant in ("q_x", "q_all"):
            xn = q412(xn)

        Bb, L, D = xn.shape
        h = np.zeros((Bb, D))
        ys = np.zeros((Bb, L, D))
        for t in range(L):
            xt = xn[:, t, :]
            delta = np.log1p(np.exp(xt))
            a_bar = np.exp(A_f * delta)
            b_bar = delta * B_f
            h = a_bar * h + b_bar * xt
            if variant in ("q_h", "q_all"):
                h = q412(h)
            y = C_f * h
            if variant in ("q_y", "q_all"):
                y = q412(y)
            ys[:, t, :] = y
        return torch.from_numpy(ys.astype(np.float32))
    return fwd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="./checkpoints/best.pt")
    ap.add_argument("--n-test", type=int, default=100)
    args = ap.parse_args()

    model, mean, std = load_model(args.ckpt)

    print("=== raw SSM parameter ranges (float) ===")
    for li, layer in enumerate(model.layers):
        k = layer.ssm
        A = (-torch.exp(k.A_log)).detach().numpy()
        B = k.B.detach().numpy()
        C = k.C_eff.detach().numpy()
        nA = int((np.abs(A) >= 2.0).sum())
        nB = int((np.abs(B) >= 2.0).sum())
        nC = int((np.abs(C) >= 2.0).sum())
        print(f" layer {li}:  A in [{A.min():+.3f}, {A.max():+.3f}]  (|A|>=2: {nA}/16)")
        print(f"           B in [{B.min():+.3f}, {B.max():+.3f}]  (|B|>=2: {nB}/16)")
        print(f"           C in [{C.min():+.3f}, {C.max():+.3f}]  (|C|>=2: {nC}/16)")

    x, labels, n_demo = get_demo_and_test_images(args.n_test)
    x_norm = (x - mean) / std

    orig = SSMKernel.forward
    evaluate(model, x_norm, labels, n_demo, "float")
    for variant in ("q_params", "q_x", "q_y", "q_h", "q_all"):
        SSMKernel.forward = make_forward(variant)
        evaluate(model, x_norm, labels, n_demo, variant)
    SSMKernel.forward = orig


if __name__ == "__main__":
    main()
