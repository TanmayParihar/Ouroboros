#!/usr/bin/env python3
"""
pinpoint_accuracy.py

Pinpoints where FPGA accuracy is lost relative to the float CPU model by
swapping the SSM recurrence in the PyTorch model with progressively more
hardware-exact implementations:

  float      : original float recurrence (expected = CPU baseline)
  hw_exact   : bit-exact replica of the synthesized RTL
               (LUT contents parsed from ip_repo .sv files, Q4.12 ops,
                truncating LUT addressing, fp_mult_sat / ADD_SAT semantics)
  hw_nolut   : Q4.12 recurrence/h-state, but softplus/exp computed in float
               and rounded to Q4.12  -> isolates LUT error vs Q4.12 precision
  hw_round   : hw_exact + round-to-nearest LUT addressing (cheap RTL fix)
  hw_interp  : hw_exact + linear interpolation between LUT entries
               (the 'good' RTL fix)

Usage (from G:\\Ouroboros2\\model):
  python pinpoint_accuracy.py --ckpt ./checkpoints/best.pt [--n-test 100]
"""

import argparse
import os
import re
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model import VisionMamba, SSMKernel  # noqa: E402

IP_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "ip_repo", "ssm_axi_wrapper_v1.0", "src")

# ---------------------------------------------------------------------------
# Parse LUT contents directly out of the synthesized .sv files (bit-exact)
# ---------------------------------------------------------------------------
def parse_lut_sv(path):
    lut = [None] * 256
    pat = re.compile(r"lut\[\s*(\d+)\]\s*=\s*16'h([0-9A-Fa-f]{4})")
    with open(path) as f:
        for line in f:
            m = pat.search(line)
            if m:
                lut[int(m.group(1))] = int(m.group(2), 16)
    assert all(v is not None for v in lut), f"incomplete LUT in {path}"
    return np.array(lut, dtype=np.int64)  # all entries positive in practice


SP_LUT  = parse_lut_sv(os.path.join(IP_SRC, "softplus_lut.sv"))
EXP_LUT = parse_lut_sv(os.path.join(IP_SRC, "exp_lut.sv"))


# ---------------------------------------------------------------------------
# Fixed-point helpers (vectorized, int64 to avoid overflow)
# ---------------------------------------------------------------------------
def s16(v):
    v = v & 0xFFFF
    return np.where(v >= 0x8000, v - 0x10000, v)


def float_to_q412_trunc(x):
    """Matches fixed_point.h float_to_q412: truncate toward zero, saturate."""
    s = x * 4096.0
    out = np.trunc(s).astype(np.int64)
    return np.clip(out, -32768, 32767)


def mult_sat_q412(a, b):
    """fp_mult_sat.sv semantics: Q4.12*Q4.12 -> Q4.12, guard bits [31:27]."""
    prod = a.astype(np.int64) * b.astype(np.int64)
    guard = (prod >> 27) & 0x1F
    ok = (guard == 0) | (guard == 0x1F)
    sat = np.where(prod >= 0, 32767, -32768)
    return np.where(ok, s16((prod >> 12) & 0xFFFF), sat)


def add_sat_recurrence(ah, bx):
    """recurrence_unit ADD_SAT: 33-bit sum, guard [32:27]."""
    total = ah + bx
    guard = (total >> 27) & 0x3F
    ok = (guard == 0) | (guard == 0x3F)
    sat = np.where(total >= 0, 32767, -32768)
    return np.where(ok, s16((total >> 12) & 0xFFFF), sat)


def sat40_to_q412(acc):
    """output_unit SATURATE: 40-bit accumulator, guard [39:27]."""
    guard = (acc >> 27) & 0x1FFF
    ok = (guard == 0) | (guard == 0x1FFF)
    sat = np.where(acc >= 0, 32767, -32768)
    return np.where(ok, s16((acc >> 12) & 0xFFFF), sat)


# ---------------------------------------------------------------------------
# LUT lookups in the four addressing flavours
# ---------------------------------------------------------------------------
def softplus_hw(x412, mode):
    """delta = softplus LUT of Q4.12 input, per RTL addressing."""
    u = (x412 + 0x8000) & 0xFFFF
    if mode == "trunc":
        addr = u >> 8
        return SP_LUT[addr]
    if mode == "round":
        addr = np.minimum((u + 128) >> 8, 255)
        return SP_LUT[addr]
    if mode == "interp":
        addr = u >> 8
        frac = (u & 0xFF).astype(np.float64) / 256.0
        lo = SP_LUT[addr]
        hi = SP_LUT[np.minimum(addr + 1, 255)]
        return np.round(lo + (hi - lo) * frac).astype(np.int64)
    raise ValueError(mode)


def exp_hw(a_delta412, mode):
    """A_bar = exp LUT of Q4.12 input (A*delta), per RTL addressing + clamp."""
    u = (a_delta412 & 0xFFFF) ^ 0x8000
    if mode == "trunc":
        t9 = u >> 7
        addr = np.minimum(t9, 255)
        return EXP_LUT[addr]
    if mode == "round":
        t9 = (u + 64) >> 7
        addr = np.minimum(t9, 255)
        return EXP_LUT[addr]
    if mode == "interp":
        t9 = u >> 7
        addr = np.minimum(t9, 255)
        frac = (u & 0x7F).astype(np.float64) / 128.0
        frac = np.where(t9 >= 256, 1.0, frac)   # clamp region holds last entry
        lo = EXP_LUT[addr]
        hi = EXP_LUT[np.minimum(addr + 1, 255)]
        return np.round(lo + (hi - lo) * frac).astype(np.int64)
    raise ValueError(mode)


# ---------------------------------------------------------------------------
# The recurrence variants (operate per layer on x: (B, L, D) float32)
# ---------------------------------------------------------------------------
def make_hw_forward(variant):
    def hw_forward(self, x):
        A_f = (-torch.exp(self.A_log)).detach().cpu().numpy().astype(np.float64)
        B_f = self.B.detach().cpu().numpy().astype(np.float64)
        C_f = self.C_eff.detach().cpu().numpy().astype(np.float64)

        # Export path: float -> Q2.14 (np.round, like get_hardware_params)
        a214 = np.clip(np.round(A_f * 16384), -32768, 32767).astype(np.int64)
        b214 = np.clip(np.round(B_f * 16384), -32768, 32767).astype(np.int64)
        c214 = np.clip(np.round(C_f * 16384), -32768, 32767).astype(np.int64)
        # ssm_datapath.sv: Q2.14 -> Q4.12 via arithmetic >>> 2 (floor)
        a412 = a214 >> 2
        b412 = b214 >> 2
        c412 = c214 >> 2

        xn = x.detach().cpu().numpy().astype(np.float64)   # (B, L, D)
        Bb, L, D = xn.shape
        x412 = float_to_q412_trunc(xn)                     # (B, L, D)

        h = np.zeros((Bb, D), dtype=np.int64)
        ys = np.zeros((Bb, L, D), dtype=np.float64)

        for t in range(L):
            xt = x412[:, t, :]                             # (B, D)

            if variant == "hw_nolut":
                # float softplus/exp, rounded to Q4.12 (LUTs removed)
                delta_f = np.log1p(np.exp(xt / 4096.0))
                delta = np.clip(np.round(delta_f * 4096), -32768, 32767).astype(np.int64)
                abar_f = np.exp((a412 / 4096.0) * (delta / 4096.0))
                A_bar = np.clip(np.round(abar_f * 4096), -32768, 32767).astype(np.int64)
                A_bar = np.broadcast_to(A_bar, xt.shape).copy()
            else:
                mode = {"hw_exact": "trunc",
                        "hw_round": "round",
                        "hw_interp": "interp"}[variant]
                delta = softplus_hw(xt, mode)              # (B, D)
                a_delta = mult_sat_q412(np.broadcast_to(a412, xt.shape), delta)
                A_bar = exp_hw(a_delta, mode)

            B_bar = mult_sat_q412(delta, np.broadcast_to(b412, xt.shape))

            ah = A_bar * h                                 # Q8.24 wide
            bx = B_bar * xt
            h = add_sat_recurrence(ah, bx)

            acc = c412 * h                                 # output_unit, 1 elem
            y412 = sat40_to_q412(acc)
            ys[:, t, :] = y412 / 4096.0

        return torch.from_numpy(ys.astype(np.float32))
    return hw_forward


# ---------------------------------------------------------------------------
# Evaluation harness
# ---------------------------------------------------------------------------
def load_model(ckpt_path):
    ckpt = torch.load(ckpt_path, map_location="cpu")
    cfg = ckpt["model_config"]
    model = VisionMamba(
        image_size=cfg["image_size"], patch_size=cfg["patch_size"],
        channels=cfg["channels"], d_model=cfg["d_model"],
        d_inner=cfg["d_inner"], n_layers=cfg["n_layers"],
        num_classes=cfg["num_classes"], conv_kernel=cfg["conv_kernel"],
    )
    model.load_state_dict(ckpt["model_state"])
    model.eval()
    mean = cfg.get("norm_mean") or (0.1307,)
    std = cfg.get("norm_std") or (0.3081,)
    return model, float(mean[0]), float(std[0])


def get_demo_and_test_images(n_test):
    import torchvision
    import torchvision.transforms as T
    ds = torchvision.datasets.MNIST(root="./data", train=False, download=True,
                                    transform=T.ToTensor())
    # demo: first occurrence of each digit (mirrors host_app.py mnist_demo)
    seen, demo_idx = set(), []
    for idx in range(len(ds)):
        lbl = int(ds[idx][1])
        if lbl not in seen:
            seen.add(lbl)
            demo_idx.append(idx)
        if len(seen) == 10:
            break
    demo_idx.sort(key=lambda i: int(ds[i][1]))
    test_idx = list(range(n_test))
    imgs, labels = [], []
    for idx in demo_idx + test_idx:
        img, lbl = ds[idx]
        imgs.append(img)
        labels.append(int(lbl))
    x = torch.stack(imgs)          # (N, 1, 28, 28)
    return x, np.array(labels), len(demo_idx)


def evaluate(model, x_norm, labels, n_demo, tag):
    with torch.no_grad():
        logits = model(x_norm)
    pred = logits.argmax(dim=1).numpy()
    demo_acc = int((pred[:n_demo] == labels[:n_demo]).sum())
    test_acc = float((pred[n_demo:] == labels[n_demo:]).mean()) if len(labels) > n_demo else float("nan")
    print(f"{tag:10s}  demo10 = {demo_acc}/10   test[{len(labels)-n_demo}] = {100*test_acc:5.1f}%   "
          f"demo_preds = {list(pred[:n_demo])}")
    return pred


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="./checkpoints/best.pt")
    ap.add_argument("--n-test", type=int, default=100)
    args = ap.parse_args()

    model, mean, std = load_model(args.ckpt)
    x, labels, n_demo = get_demo_and_test_images(args.n_test)
    x_norm = (x - mean) / std

    print(f"labels demo10        = {list(labels[:n_demo])}")

    orig_forward = SSMKernel.forward
    evaluate(model, x_norm, labels, n_demo, "float")

    for variant in ("hw_exact", "hw_nolut", "hw_round", "hw_interp"):
        SSMKernel.forward = make_hw_forward(variant)
        evaluate(model, x_norm, labels, n_demo, variant)

    SSMKernel.forward = orig_forward


if __name__ == "__main__":
    main()
