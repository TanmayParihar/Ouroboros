#!/usr/bin/env python3
"""
train_hw.py — Hardware-constrained (QAT) retraining of VisionMamba.

The deployed accelerator computes the SSM recurrence in Q4.12 with hard
saturation at [-8, +8). The original float model develops hidden states up
to ~250, which the hardware clips — destroying accuracy (measured: 88% float
-> 36-37% bit-exact, see pinpoint_*.py).

This script retrains with the SSM datapath constrained exactly like the
hardware: x, h, and y are fake-quantized to Q4.12 (round to 1/4096 grid,
clamp to [-8, 8)) with straight-through gradients. The model learns to keep
its dynamics inside the representable range, so the EXISTING bitstream works
unmodified — only the weights (ELF) change.

Usage:
  python train_hw.py --epochs 20 --save-dir ./checkpoints_hw
Then validate bit-exact:
  python pinpoint_accuracy.py --ckpt ./checkpoints_hw/best.pt
"""

import argparse
import os
import sys
import time

import torch
import torch.nn as nn
import torch.optim as optim

try:
    from tqdm import tqdm
except ImportError:  # graceful fallback if tqdm isn't installed
    def tqdm(iterable, **kwargs):
        return iterable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model import VisionMamba, SSMKernel  # noqa: E402
from train import DATASET_NORM, mnist_loaders  # noqa: E402
from pinpoint_accuracy import SP_LUT, EXP_LUT  # noqa: E402  (parsed from RTL .sv)

Q412_LSB = 1.0 / 4096.0
Q412_MAX = 8.0 - Q412_LSB

# RTL LUT contents as float tensors (Q4.12 -> real value)
_SP_LUT_T = torch.from_numpy((SP_LUT / 4096.0).astype("float32"))
_EXP_LUT_T = torch.from_numpy((EXP_LUT / 4096.0).astype("float32"))


def fake_q412(v: torch.Tensor) -> torch.Tensor:
    """Clamp to [-8, 8) with the NATURAL clamp gradient (zero where
    saturated, so training is pushed away from the clip region), then
    round to the Q4.12 grid with a straight-through estimator."""
    v_c = torch.clamp(v, -8.0, Q412_MAX)          # real gradient: 0 outside
    q = torch.round(v_c * 4096.0) / 4096.0        # STE only for rounding
    return v_c + (q - v_c).detach()


def fake_q412_trunc(v: torch.Tensor) -> torch.Tensor:
    """Same, but truncating toward -inf like the RTL's bit-slice [27:12]
    (used for the h register and y output)."""
    v_c = torch.clamp(v, -8.0, Q412_MAX)
    q = torch.floor(v_c * 4096.0) / 4096.0
    return v_c + (q - v_c).detach()


def ste_to(float_val: torch.Tensor, exact_val: torch.Tensor) -> torch.Tensor:
    """Forward = exact_val (hardware-exact), backward = d(float_val)."""
    return float_val + (exact_val - float_val).detach()


def softplus_lut(x_q: torch.Tensor, x_float_sp: torch.Tensor) -> torch.Tensor:
    """RTL softplus_lut: addr = (u16(x*4096) + 0x8000) >> 8."""
    xi = torch.round(x_q * 4096.0).long()                  # already on grid
    addr = ((xi + 0x8000) & 0xFFFF) >> 8
    lut = _SP_LUT_T.to(x_q.device)
    return ste_to(x_float_sp, lut[addr])


def exp_lut(ad_q: torch.Tensor, abar_float: torch.Tensor) -> torch.Tensor:
    """RTL exp_lut with clamp fix: t9 = (u16 ^ 0x8000) >> 7, clamp >=256."""
    ai = torch.round(ad_q * 4096.0).long()
    t9 = (((ai & 0xFFFF) ^ 0x8000) & 0xFFFF) >> 7
    addr = torch.clamp(t9, max=255)
    lut = _EXP_LUT_T.to(ad_q.device)
    return ste_to(abar_float, lut[addr])


def hw_constrained_forward(self, x: torch.Tensor) -> torch.Tensor:
    """SSMKernel.forward bit-exact to the RTL (LUTs included).
    Forward pass reproduces the hardware; gradients flow through the
    float-math path via straight-through estimators."""
    A = -torch.exp(self.A_log)                # (D,)

    # Parameters as the HW sees them: Q2.14 (round) -> >>2 -> Q4.12
    A_q = ste_to(A, torch.floor(torch.round(torch.clamp(A, -2.0, 2.0 - 1 / 16384) * 16384) / 4) / 4096.0)
    B_q = ste_to(self.B, torch.floor(torch.round(torch.clamp(self.B, -2.0, 2.0 - 1 / 16384) * 16384) / 4) / 4096.0)
    C_q = ste_to(self.C_eff, torch.floor(torch.round(torch.clamp(self.C_eff, -2.0, 2.0 - 1 / 16384) * 16384) / 4) / 4096.0)

    x = fake_q412(x)                          # HW quantizes incoming tokens

    delta_f = torch.nn.functional.softplus(x)
    delta = softplus_lut(x, delta_f)          # exact LUT fwd, softplus grad

    a_delta = fake_q412(A_q * delta)          # fp_mult_sat
    A_bar = exp_lut(a_delta, torch.exp(A_q * delta))
    B_bar = fake_q412(delta * B_q)            # fp_mult_sat
    u = B_bar * x

    Bb, L, D = x.shape
    h = torch.zeros(Bb, D, device=x.device, dtype=x.dtype)
    ys = torch.zeros(Bb, L, D, device=x.device, dtype=x.dtype)
    for t in range(L):
        h = fake_q412_trunc(A_bar[:, t, :] * h + u[:, t, :])   # ADD_SAT
        ys[:, t, :] = fake_q412_trunc(C_q * h)                  # output_unit
    return ys


def train_epoch_bar(model, loader, optimizer, criterion, device, epoch, epochs,
                    grad_clip=1.0):
    model.train()
    running_loss, correct, total = 0.0, 0, 0
    bar = tqdm(loader, desc=f"Epoch {epoch}/{epochs} [train]",
               unit="batch", leave=False, dynamic_ncols=True)
    for i, (imgs, labels) in enumerate(bar):
        imgs, labels = imgs.to(device), labels.to(device)
        optimizer.zero_grad()
        logits = model(imgs)
        loss = criterion(logits, labels)
        loss.backward()
        if grad_clip > 0:
            nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
        optimizer.step()

        running_loss += loss.item()
        correct += logits.argmax(dim=1).eq(labels).sum().item()
        total += len(labels)
        if hasattr(bar, "set_postfix"):
            bar.set_postfix(loss=f"{running_loss/(i+1):.4f}",
                            acc=f"{100*correct/total:5.1f}%")
    return running_loss / len(loader), 100.0 * correct / total


@torch.no_grad()
def evaluate_bar(model, loader, criterion, device, epoch, epochs):
    model.eval()
    total_loss, correct, total = 0.0, 0, 0
    bar = tqdm(loader, desc=f"Epoch {epoch}/{epochs} [test] ",
               unit="batch", leave=False, dynamic_ncols=True)
    for imgs, labels in bar:
        imgs, labels = imgs.to(device), labels.to(device)
        logits = model(imgs)
        total_loss += criterion(logits, labels).item()
        correct += logits.argmax(1).eq(labels).sum().item()
        total += len(labels)
        if hasattr(bar, "set_postfix"):
            bar.set_postfix(acc=f"{100*correct/total:5.1f}%")
    return total_loss / len(loader), 100.0 * correct / total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs",     type=int, default=20)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr",         type=float, default=1e-4)
    ap.add_argument("--data-dir",   default="./data")
    ap.add_argument("--save-dir",   default="./checkpoints_hw")
    ap.add_argument("--init-from",  default="./checkpoints_hw/best.pt",
                    help="warm-start checkpoint ('' = scratch)")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Device : {device}")

    SSMKernel.forward = hw_constrained_forward
    print("SSMKernel.forward patched with Q4.12 hardware constraints")

    train_loader, test_loader = mnist_loaders(args.batch_size, args.data_dir)

    model = VisionMamba(
        image_size=28, patch_size=2, channels=1,
        d_model=16, d_inner=16, n_layers=2,
        num_classes=10, conv_kernel=4,
    ).to(device)

    if args.init_from:
        ckpt = torch.load(args.init_from, map_location=device)
        model.load_state_dict(ckpt["model_state"])
        print(f"Warm-started from {args.init_from} "
              f"(float test_acc={ckpt.get('test_acc', float('nan')):.2f}%)")

    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    optimizer = optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=args.epochs, eta_min=1e-5)

    os.makedirs(args.save_dir, exist_ok=True)
    best_acc = 0.0

    overall = tqdm(total=args.epochs, desc="Overall", unit="epoch",
                   position=0, dynamic_ncols=True)
    for epoch in range(1, args.epochs + 1):
        print(f"\nEpoch {epoch:3d}/{args.epochs}  lr={scheduler.get_last_lr()[0]:.6f}")
        t0 = time.time()
        tr_loss, tr_acc = train_epoch_bar(model, train_loader, optimizer,
                                          criterion, device, epoch, args.epochs)
        te_loss, te_acc = evaluate_bar(model, test_loader, criterion, device,
                                       epoch, args.epochs)
        scheduler.step()
        print(f"  Train  loss={tr_loss:.4f}  acc={tr_acc:.2f}%")
        print(f"  Test   loss={te_loss:.4f}  acc={te_acc:.2f}%  ({time.time()-t0:.0f}s)")

        ckpt = {
            "epoch": epoch,
            "test_acc": te_acc,
            "model_state": model.state_dict(),
            "model_config": {
                "image_size": 28, "patch_size": 2, "channels": 1,
                "d_model": 16, "d_inner": 16, "n_layers": 2,
                "num_classes": 10, "conv_kernel": 4,
                "dataset": "mnist",
                "norm_mean": list(DATASET_NORM["mnist"]["mean"]),
                "norm_std":  list(DATASET_NORM["mnist"]["std"]),
            },
        }
        torch.save(ckpt, os.path.join(args.save_dir, "last.pt"))
        if te_acc > best_acc:
            best_acc = te_acc
            torch.save(ckpt, os.path.join(args.save_dir, "best.pt"))
            print(f"  *** New best: {best_acc:.2f}% ***")

        if hasattr(overall, "set_postfix"):
            overall.set_postfix(best=f"{best_acc:.2f}%", last=f"{te_acc:.2f}%")
        overall.update(1)

    if hasattr(overall, "close"):
        overall.close()
    print(f"\nDone. Best HW-constrained test accuracy: {best_acc:.2f}%")
    print("Validate bit-exact:  python pinpoint_accuracy.py --ckpt "
          f"{args.save_dir}/best.pt")


if __name__ == "__main__":
    main()
