"""
train.py — Train VisionMamba on MNIST (default) or CIFAR-10.

This script is NOT run automatically — invoke it manually when ready:

  # MNIST (recommended first target, ~95 % in 20 epochs)
  python train.py --dataset mnist --epochs 20

  # CIFAR-10 (harder; ~50-55 % expected with this tiny model)
  python train.py --dataset cifar10 --epochs 40 --d-model 32

After training, run:
  python quantize_export.py --ckpt checkpoints/best.pt --out-dir ./sd_export

Hardware sizing note
--------------------
d_inner is fixed at 16 (= SSM_STATE_DIM).  Changing d_model widens the
linear layers only; the SSM accelerator time is unaffected.

For MNIST 28×28 with the default settings:
  patch_size=2  →  seq_len = 196 (matches SSM_SEQ_LEN)
  patch_dim = 4
  d_model = 16, d_inner = 16, n_layers = 2
  ≈ 2.2 K parameters
"""

import argparse
import os
import time

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader
import torchvision
import torchvision.transforms as T

from model import VisionMamba


# ---------------------------------------------------------------------------
# Dataset → (mean, std) lookup
# Single source of truth for the normalisation stats applied to every input
# image. Training, host-side verification, and the firmware's patch-embedding
# path all read from here (directly or via the checkpoint / config.bin).
# ---------------------------------------------------------------------------
DATASET_NORM = {
    "mnist":   {"mean": (0.1307,), "std": (0.3081,)},
    # CIFAR-10 is converted to grayscale during training, hence single-channel
    # mean/std rather than the canonical 3-channel RGB numbers.
    "cifar10": {"mean": (0.4734,), "std": (0.2516,)},
}


# ---------------------------------------------------------------------------
# Dataset loaders
# ---------------------------------------------------------------------------

def mnist_loaders(batch_size: int, data_dir: str):
    """28×28 greyscale, 10 classes."""
    stats    = DATASET_NORM["mnist"]
    norm     = T.Normalize(stats["mean"], stats["std"])
    train_tf = T.Compose([T.ToTensor(), norm])
    test_tf  = T.Compose([T.ToTensor(), norm])

    train_ds = torchvision.datasets.MNIST(
        data_dir, train=True,  download=True, transform=train_tf)
    test_ds  = torchvision.datasets.MNIST(
        data_dir, train=False, download=True, transform=test_tf)

    kw = dict(batch_size=batch_size, num_workers=2, pin_memory=True)
    return (DataLoader(train_ds, shuffle=True,  **kw),
            DataLoader(test_ds,  shuffle=False, **kw))


def cifar10_loaders(batch_size: int, data_dir: str):
    """
    CIFAR-10 resized to 28×28 greyscale so the same hardware config applies.
    Colour information is lost; accuracy ceiling is lower (~55-60 %).
    """
    stats = DATASET_NORM["cifar10"]
    norm  = T.Normalize(stats["mean"], stats["std"])

    train_tf = T.Compose([
        T.Resize(28),
        T.Grayscale(),
        T.RandomHorizontalFlip(),
        T.ToTensor(),
        norm,
    ])
    test_tf = T.Compose([
        T.Resize(28),
        T.Grayscale(),
        T.ToTensor(),
        norm,
    ])

    train_ds = torchvision.datasets.CIFAR10(
        data_dir, train=True,  download=True, transform=train_tf)
    test_ds  = torchvision.datasets.CIFAR10(
        data_dir, train=False, download=True, transform=test_tf)

    kw = dict(batch_size=batch_size, num_workers=2, pin_memory=True)
    return (DataLoader(train_ds, shuffle=True,  **kw),
            DataLoader(test_ds,  shuffle=False, **kw))


# ---------------------------------------------------------------------------
# Training and evaluation
# ---------------------------------------------------------------------------

def train_epoch(model, loader, optimizer, criterion, device, grad_clip=1.0):
    model.train()
    running_loss = 0.0
    correct = 0
    total   = 0

    for i, (imgs, labels) in enumerate(loader):
        imgs, labels = imgs.to(device), labels.to(device)

        optimizer.zero_grad()
        logits = model(imgs)
        loss   = criterion(logits, labels)
        loss.backward()

        if grad_clip > 0:
            nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
        optimizer.step()

        running_loss += loss.item()
        preds   = logits.argmax(dim=1)
        correct += preds.eq(labels).sum().item()
        total   += len(labels)

        if (i + 1) % 100 == 0:
            print(f"    step {i+1:4d}/{len(loader)}  "
                  f"loss={running_loss/(i+1):.4f}  "
                  f"acc={100*correct/total:5.1f}%")

    return running_loss / len(loader), 100.0 * correct / total


@torch.no_grad()
def evaluate(model, loader, criterion, device):
    model.eval()
    total_loss = 0.0
    correct    = 0
    total      = 0

    for imgs, labels in loader:
        imgs, labels = imgs.to(device), labels.to(device)
        logits = model(imgs)
        total_loss += criterion(logits, labels).item()
        correct    += logits.argmax(1).eq(labels).sum().item()
        total      += len(labels)

    return total_loss / len(loader), 100.0 * correct / total


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Train VisionMamba")
    parser.add_argument("--dataset",    choices=["mnist", "cifar10"],
                        default="mnist", help="Dataset to train on")
    parser.add_argument("--epochs",     type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr",         type=float, default=1e-3,
                        help="Peak learning rate for AdamW + cosine decay")
    parser.add_argument("--d-model",    type=int, default=16,
                        help="Embedding dimension (d_inner stays 16)")
    parser.add_argument("--n-layers",   type=int, default=2,
                        help="Number of Mamba layers")
    parser.add_argument("--data-dir",   default="./data")
    parser.add_argument("--save-dir",   default="./checkpoints")
    parser.add_argument("--device",     default="auto",
                        help="auto | cpu | cuda | mps")
    args = parser.parse_args()

    # ---- Device ----
    if args.device == "auto":
        if torch.cuda.is_available():
            device = "cuda"
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            device = "mps"
        else:
            device = "cpu"
    else:
        device = args.device
    print(f"Device : {device}")

    # ---- Data ----
    if args.dataset == "mnist":
        train_loader, test_loader = mnist_loaders(args.batch_size, args.data_dir)
        channels = 1
    else:
        train_loader, test_loader = cifar10_loaders(args.batch_size, args.data_dir)
        channels = 1  # grayscale

    # ---- Model ----
    model = VisionMamba(
        image_size  = 28,
        patch_size  = 2,
        channels    = channels,
        d_model     = args.d_model,
        d_inner     = 16,           # fixed — must match SSM_STATE_DIM
        n_layers    = args.n_layers,
        num_classes = 10,
        conv_kernel = 4,
    ).to(device)

    print(f"Model  : VisionMamba  {model.count_params():,} params")
    print(f"         seq_len={model.seq_len}  patch_dim={model.patch_dim}  "
          f"d_model={args.d_model}  d_inner=16  layers={args.n_layers}")

    # ---- Optimiser and LR schedule ----
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    optimizer = optim.AdamW(model.parameters(),
                            lr=args.lr, weight_decay=1e-4)
    scheduler = optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=args.epochs, eta_min=1e-5)

    os.makedirs(args.save_dir, exist_ok=True)
    best_acc = 0.0

    # ---- Training loop ----
    for epoch in range(1, args.epochs + 1):
        lr_now = scheduler.get_last_lr()[0]
        print(f"\nEpoch {epoch:3d}/{args.epochs}  lr={lr_now:.6f}")

        t0 = time.time()
        tr_loss, tr_acc = train_epoch(
            model, train_loader, optimizer, criterion, device)
        te_loss, te_acc = evaluate(
            model, test_loader,  criterion, device)
        scheduler.step()

        elapsed = time.time() - t0
        print(f"  Train  loss={tr_loss:.4f}  acc={tr_acc:.2f}%")
        print(f"  Test   loss={te_loss:.4f}  acc={te_acc:.2f}%  "
              f"({elapsed:.0f}s)")

        # Save checkpoint
        ckpt = {
            "epoch"       : epoch,
            "test_acc"    : te_acc,
            "model_state" : model.state_dict(),
            "model_config": {
                # All fields required by quantize_export.py
                "image_size"  : model.image_size,
                "patch_size"  : model.patch_size,
                "channels"    : model.channels,
                "d_model"     : model.d_model,
                "d_inner"     : model.d_inner,
                "n_layers"    : model.n_layers,
                "num_classes" : model.num_classes,
                "conv_kernel" : model.conv_kernel,
                "dataset"     : args.dataset,
                # Input-normalisation stats used at training time. Carried
                # into config.bin by quantize_export.py so the firmware's
                # patch-embedding path uses exactly the same transform.
                "norm_mean"   : list(DATASET_NORM[args.dataset]["mean"]),
                "norm_std"    : list(DATASET_NORM[args.dataset]["std"]),
            },
        }
        torch.save(ckpt, os.path.join(args.save_dir, "last.pt"))

        if te_acc > best_acc:
            best_acc = te_acc
            torch.save(ckpt, os.path.join(args.save_dir, "best.pt"))
            print(f"  *** New best: {best_acc:.2f}% — saved to {args.save_dir}/best.pt ***")

    print(f"\nDone.  Best test accuracy: {best_acc:.2f}%")
    print(f"Next step:")
    print(f"  python quantize_export.py --ckpt {args.save_dir}/best.pt "
          f"--out-dir ./sd_export --verify")


if __name__ == "__main__":
    main()
