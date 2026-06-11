"""
quantize_export.py — Export a trained VisionMamba checkpoint to binary files
                     suitable for loading from an SD card on the Zynq-7020.

Usage
-----
  python quantize_export.py --ckpt checkpoints/best.pt --out-dir ./sd_export

  # With numerical verification (prints max abs difference per tensor):
  python quantize_export.py --ckpt checkpoints/best.pt --out-dir ./sd_export --verify

Output layout  (matches sd_loader.c / inference.c exactly)
-------------------------------------------------------------
  sd_export/
    config.bin                 model_config_t packed struct (12 × uint32, LE)
    weights/
      patch_embed_w.bin        float32, shape (patch_dim, d_model)  [transposed]
      patch_embed_b.bin        float32, shape (d_model,)
      layer_<n>/
        in_proj_w.bin          float32, shape (d_model, 2*d_inner)  [transposed]
        in_proj_b.bin          float32, shape (2*d_inner,)
        conv_w.bin             float32, shape (d_inner, conv_kernel) [squeezed]
        conv_b.bin             float32, shape (d_inner,)
        out_proj_w.bin         float32, shape (d_inner, d_model)     [transposed]
        out_proj_b.bin         float32, shape (d_model,)
        A.bin                  int16 Q2.14, shape (d_inner, SSM_STATE_DIM)
        B.bin                  int16 Q2.14, shape (d_inner, SSM_STATE_DIM)
        C.bin                  int16 Q2.14, shape (d_inner, SSM_STATE_DIM)
      cls_head_w.bin           float32, shape (d_model, num_classes)  [transposed]
      cls_head_b.bin           float32, shape (num_classes,)

Weight transposition note
--------------------------
PyTorch nn.Linear stores weights as (out_features, in_features).
inference.c expects row-major (in_size, out_size) — i.e. the transpose.
Every nn.Linear weight is therefore saved as  W.T  (numpy .T).
Conv1d weights are (d_inner, 1, kernel) and are squeezed to (d_inner, kernel);
  no transpose is needed (channel c, tap k  →  w[c * kernel + k] in C).
"""

import argparse
import os
import struct

import numpy as np
import torch

from model import VisionMamba, SSM_STATE_DIM

# ---------------------------------------------------------------------------
# config.bin magic word  (must match sd_loader.h CONFIG_MAGIC)
# ---------------------------------------------------------------------------
CONFIG_MAGIC = 0x0EB050B0   # "OUROBOROS" mnemonic

# Must match MODEL_MAX_INPUT_CHANNELS in sd_loader.h.
MAX_INPUT_CHANNELS = 4

# Fallback normalisation values by dataset name — used only when the
# checkpoint was produced by an older train.py that didn't record
# norm_mean / norm_std explicitly. Prefer the values saved in the
# checkpoint's model_config whenever they are present.
_DATASET_DEFAULT_NORM = {
    "mnist":   ((0.1307,), (0.3081,)),
    "cifar10": ((0.4734,), (0.2516,)),   # grayscale-converted training pipeline
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def save_f32(path: str, arr: np.ndarray) -> None:
    """Write a flat float32 binary file, little-endian."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arr.astype(np.float32).flatten("C").tofile(path)
    print(f"  [f32] {os.path.relpath(path):<55s}  {arr.shape}  {arr.nbytes} B")


def save_i16(path: str, arr: np.ndarray) -> None:
    """Write a flat int16 binary file, little-endian."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arr.astype(np.int16).flatten("C").tofile(path)
    print(f"  [i16] {os.path.relpath(path):<55s}  {arr.shape}  {arr.nbytes} B")


def tensor_to_numpy(t: torch.Tensor) -> np.ndarray:
    return t.detach().float().cpu().numpy()


# ---------------------------------------------------------------------------
# config.bin
# ---------------------------------------------------------------------------

def _resolve_norm(cfg: dict) -> tuple[list[float], list[float]]:
    """
    Return (mean, std) lists of length cfg["channels"], pulling from the
    checkpoint's model_config when available, else falling back to the
    dataset default table. Raises if neither source is usable.
    """
    channels = int(cfg["channels"])
    mean = cfg.get("norm_mean")
    std  = cfg.get("norm_std")
    if mean is not None and std is not None:
        mean = list(mean)
        std  = list(std)
    else:
        dataset = cfg.get("dataset")
        if dataset not in _DATASET_DEFAULT_NORM:
            raise ValueError(
                "Checkpoint lacks norm_mean/norm_std and dataset "
                f"{dataset!r} has no default. Re-train with the updated "
                "train.py, or add --norm-mean / --norm-std to this script."
            )
        mean, std = (list(x) for x in _DATASET_DEFAULT_NORM[dataset])

    # Broadcast a single-element mean/std (grayscale) over requested channels.
    if len(mean) == 1 and channels > 1:
        mean = mean * channels
    if len(std) == 1 and channels > 1:
        std  = std  * channels

    if len(mean) != channels or len(std) != channels:
        raise ValueError(
            f"norm_mean/norm_std length must match channels={channels}; "
            f"got mean={mean}, std={std}"
        )
    if any(s <= 0.0 for s in std):
        raise ValueError(f"norm_std must be strictly positive; got {std}")
    if channels > MAX_INPUT_CHANNELS:
        raise ValueError(
            f"channels={channels} exceeds MAX_INPUT_CHANNELS="
            f"{MAX_INPUT_CHANNELS}. Raise MODEL_MAX_INPUT_CHANNELS in "
            f"sd_loader.h and this script to match."
        )
    return mean, std


def export_config(cfg: dict, out_dir: str) -> None:
    """
    Pack model_config_t to match sd_loader.h exactly:

      Header: 12 × uint32 little-endian (see field list below)
      Trailer: MAX_INPUT_CHANNELS × float32 norm_mean
               MAX_INPUT_CHANNELS × float32 norm_std

    Unused trailer slots are filled with 0.0 (mean) / 1.0 (std) so a
    firmware build with a larger MAX_INPUT_CHANNELS keeps well-defined
    behaviour for channels the model doesn't actually use.
    """
    header_fields = [
        CONFIG_MAGIC,
        cfg["n_layers"],                                           # num_layers
        cfg["d_model"],
        cfg["d_inner"],
        cfg["patch_size"],
        cfg["image_size"],                                         # image_height
        cfg["image_size"],                                         # image_width
        cfg["channels"],                                           # image_channels
        cfg["num_classes"],
        (cfg["image_size"] // cfg["patch_size"]) ** 2,            # seq_len
        cfg["patch_size"] * cfg["patch_size"] * cfg["channels"],  # patch_dim
        cfg["conv_kernel"],
    ]
    assert len(header_fields) == 12

    mean, std = _resolve_norm(cfg)
    channels  = int(cfg["channels"])

    mean_padded = mean + [0.0] * (MAX_INPUT_CHANNELS - channels)
    std_padded  = std  + [1.0] * (MAX_INPUT_CHANNELS - channels)

    packed = (
        struct.pack(f"<12I", *header_fields)
        + struct.pack(f"<{MAX_INPUT_CHANNELS}f", *mean_padded)
        + struct.pack(f"<{MAX_INPUT_CHANNELS}f", *std_padded)
    )

    path = os.path.join(out_dir, "config.bin")
    os.makedirs(out_dir, exist_ok=True)
    with open(path, "wb") as f:
        f.write(packed)
    print(f"  [cfg] {os.path.relpath(path):<55s}  "
          f"12 u32 + 2×{MAX_INPUT_CHANNELS} f32 = {len(packed)} B")
    print(f"        magic=0x{CONFIG_MAGIC:08X}  layers={cfg['n_layers']}  "
          f"d_model={cfg['d_model']}  d_inner={cfg['d_inner']}  "
          f"patch={cfg['patch_size']}  "
          f"img={cfg['image_size']}×{cfg['image_size']}×{cfg['channels']}  "
          f"classes={cfg['num_classes']}  "
          f"seq={(cfg['image_size'] // cfg['patch_size']) ** 2}  "
          f"patch_dim={cfg['patch_size'] * cfg['patch_size'] * cfg['channels']}  "
          f"conv_k={cfg['conv_kernel']}")
    print(f"        norm_mean={mean}  norm_std={std}")


# ---------------------------------------------------------------------------
# Weight export
# ---------------------------------------------------------------------------

def export_weights(model: VisionMamba, out_dir: str, verify: bool) -> None:
    w_dir = os.path.join(out_dir, "weights")
    os.makedirs(w_dir, exist_ok=True)

    # ------------------------------------------------------------------
    # Patch embedding
    # ------------------------------------------------------------------
    # nn.Linear weight: (d_model, patch_dim) → transpose → (patch_dim, d_model)
    pe_w = tensor_to_numpy(model.patch_embed.weight).T     # (patch_dim, d_model)
    pe_b = tensor_to_numpy(model.patch_embed.bias)         # (d_model,)
    save_f32(os.path.join(w_dir, "patch_embed_w.bin"), pe_w)
    save_f32(os.path.join(w_dir, "patch_embed_b.bin"), pe_b)

    if verify:
        _verify_patch_embed(model, pe_w, pe_b)

    # ------------------------------------------------------------------
    # Per-layer weights
    # ------------------------------------------------------------------
    for i, block in enumerate(model.layers):
        layer_dir = os.path.join(w_dir, f"layer_{i}")
        os.makedirs(layer_dir, exist_ok=True)
        print(f"  Layer {i}:")

        # in_proj: nn.Linear (2*d_inner, d_model) → T → (d_model, 2*d_inner)
        ip_w = tensor_to_numpy(block.in_proj.weight).T
        ip_b = tensor_to_numpy(block.in_proj.bias)
        save_f32(os.path.join(layer_dir, "in_proj_w.bin"), ip_w)
        save_f32(os.path.join(layer_dir, "in_proj_b.bin"), ip_b)

        # conv1d: nn.Conv1d weight (d_inner, 1, kernel) → squeeze → (d_inner, kernel)
        #
        # Kernel orientation: PyTorch applies cross-correlation, and with
        #   nn.Conv1d(..., padding=kernel-1, stride=1)  followed by  [:L]
        # the effective op is:
        #   y[t] = Σ_{m=0..K-1} w[K-1-m] * x[t-m]
        # while inference.c's causal loop computes:
        #   y[t] = Σ_{k=0..K-1} w[k]     * x[t-k]
        # These agree iff we reverse the kernel along the time axis on export.
        # Bias has no ordering concern.
        cv_w = tensor_to_numpy(block.conv1d.weight).squeeze(1)   # (d_inner, kernel)
        cv_w = np.ascontiguousarray(cv_w[:, ::-1])               # reverse each channel's taps
        cv_b = tensor_to_numpy(block.conv1d.bias)                 # (d_inner,)
        save_f32(os.path.join(layer_dir, "conv_w.bin"), cv_w)
        save_f32(os.path.join(layer_dir, "conv_b.bin"), cv_b)

        # out_proj: nn.Linear (d_model, d_inner) → T → (d_inner, d_model)
        op_w = tensor_to_numpy(block.out_proj.weight).T
        op_b = tensor_to_numpy(block.out_proj.bias)
        save_f32(os.path.join(layer_dir, "out_proj_w.bin"), op_w)
        save_f32(os.path.join(layer_dir, "out_proj_b.bin"), op_b)

        # SSM parameters — quantised to Q2.14 int16
        A_hw, B_hw, C_hw = block.ssm.get_hardware_params(n_state=SSM_STATE_DIM)
        save_i16(os.path.join(layer_dir, "A.bin"), A_hw)
        save_i16(os.path.join(layer_dir, "B.bin"), B_hw)
        save_i16(os.path.join(layer_dir, "C.bin"), C_hw)

        if verify:
            _verify_ssm_params(block.ssm, A_hw, B_hw, C_hw, layer=i)

    # ------------------------------------------------------------------
    # Classification head
    # ------------------------------------------------------------------
    # nn.Linear weight: (num_classes, d_model) → T → (d_model, num_classes)
    ch_w = tensor_to_numpy(model.head.weight).T
    ch_b = tensor_to_numpy(model.head.bias)
    save_f32(os.path.join(w_dir, "cls_head_w.bin"), ch_w)
    save_f32(os.path.join(w_dir, "cls_head_b.bin"), ch_b)


# ---------------------------------------------------------------------------
# Verification helpers
# ---------------------------------------------------------------------------

def _verify_patch_embed(model: VisionMamba,
                        pe_w_exported: np.ndarray,
                        pe_b_exported: np.ndarray) -> None:
    """Verify patch_embed round-trip: torch vs exported numpy array."""
    import torch.nn.functional as F

    torch.manual_seed(42)
    dummy_patch = torch.randn(1, model.patch_dim)
    ref = model.patch_embed(dummy_patch).detach().numpy().flatten()

    # Replicate inference.c linear() with exported weights
    out = pe_w_exported.T @ dummy_patch.numpy().flatten() + pe_b_exported
    diff = np.abs(ref - out).max()
    status = "OK" if diff < 1e-5 else f"WARN  max_diff={diff:.3e}"
    print(f"    [verify] patch_embed  max_diff={diff:.3e}  {status}")


def _verify_ssm_params(ssm_kernel, A_hw, B_hw, C_hw, layer: int) -> None:
    """
    Check that dequantised Q2.14 params are close to the float originals.
    Acceptable error: ±2^-14 ≈ 6.1e-5 per value (half LSB).
    """
    Q214 = 16384.0
    A_dq = A_hw[:, 0].astype(np.float32) / Q214
    B_dq = B_hw[:, 0].astype(np.float32) / Q214
    C_dq = C_hw[:, 0].astype(np.float32) / Q214

    A_f = (-torch.exp(ssm_kernel.A_log)).detach().cpu().numpy()
    B_f = ssm_kernel.B.detach().cpu().numpy()
    C_f = ssm_kernel.C_eff.detach().cpu().numpy()

    tol = 2.0 / Q214   # allow one LSB on either side

    for name, ref, dq in [("A", A_f, A_dq), ("B", B_f, B_dq), ("C", C_f, C_dq)]:
        diff = np.abs(ref - dq).max()
        clipped = np.any(np.abs(ref) > (32767.0 / Q214))
        flag = ""
        if clipped:
            flag = "  CLIP WARNING: values outside Q2.14 range!"
        elif diff > tol:
            flag = f"  WARN diff={diff:.3e} > tol={tol:.3e}"
        else:
            flag = "  OK"
        print(f"    [verify] layer={layer} {name}  max_diff={diff:.3e}{flag}")


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def print_summary(out_dir: str) -> None:
    total_bytes = 0
    file_count  = 0
    for root, _dirs, files in os.walk(out_dir):
        for f in files:
            p = os.path.join(root, f)
            b = os.path.getsize(p)
            total_bytes += b
            file_count  += 1
    print(f"\n{'='*60}")
    print(f"Export complete:  {file_count} files  "
          f"{total_bytes/1024:.1f} KiB  →  {out_dir}/")
    print(f"{'='*60}")
    print(f"SD card layout:")
    print(f"  Copy the entire  {out_dir}/  tree to the SD root so that")
    print(f"  the Zynq app sees:")
    print(f"    0:/config.bin")
    print(f"    0:/weights/patch_embed_w.bin")
    print(f"    0:/weights/layer_0/A.bin   ... etc.")
    print(f"{'='*60}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Export VisionMamba checkpoint to SD-card binary files")
    parser.add_argument("--ckpt",    required=True,
                        help="Path to checkpoint file (e.g. checkpoints/best.pt)")
    parser.add_argument("--out-dir", default="./sd_export",
                        help="Output directory (default: ./sd_export)")
    parser.add_argument("--verify",  action="store_true",
                        help="Run numerical verification of exported weights")
    args = parser.parse_args()

    # ---- Load checkpoint ----
    print(f"Loading checkpoint: {args.ckpt}")
    ckpt = torch.load(args.ckpt, map_location="cpu")

    cfg = ckpt["model_config"]
    print(f"  Dataset  : {cfg.get('dataset', 'unknown')}")
    print(f"  Test acc : {ckpt.get('test_acc', float('nan')):.2f}%  "
          f"(epoch {ckpt.get('epoch', '?')})")
    print(f"  Config   : {cfg}")

    # ---- Reconstruct model ----
    model = VisionMamba(
        image_size  = cfg["image_size"],
        patch_size  = cfg["patch_size"],
        channels    = cfg["channels"],
        d_model     = cfg["d_model"],
        d_inner     = cfg["d_inner"],
        n_layers    = cfg["n_layers"],
        num_classes = cfg["num_classes"],
        conv_kernel = cfg["conv_kernel"],
    )
    model.load_state_dict(ckpt["model_state"])
    model.eval()
    print(f"  Params   : {model.count_params():,}")
    print()

    # ---- Export ----
    print(f"Exporting to: {args.out_dir}/")
    print()
    export_config(cfg, args.out_dir)
    print()
    export_weights(model, args.out_dir, verify=args.verify)
    print_summary(args.out_dir)


if __name__ == "__main__":
    main()
