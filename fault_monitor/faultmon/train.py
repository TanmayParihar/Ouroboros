"""Training for the CNN and the hardware-constrained Mamba on pre-generated windows.

Windows live on the GPU as u8 log-mel frames; the window normalisation (``frontend.window_u16``: pure integer
arithmetic) is redone on the GPU per batch, so training sees exactly the numbers the firmware computes.

Mamba schedule = MineBoros: float -> hardware-aware (parallel scan + LUTs + Q2.14 params + state penalty) ->
exact QAT (sequential scan, bit-identical to the simulator) -> export gated on the bit-exact simulator.
Every epoch is logged and checkpointed (``last.pt``), and a run can resume.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, Optional

import numpy as np
import torch
import torch.nn as nn

from . import FM_ROOT, spec as S
from . import MINE_ROOT  # noqa: F401
from mineboros import qat as qat_mod                        # noqa: E402
from mineboros.export import export_gated, to_bundle        # noqa: E402

SETS = FM_ROOT / "data" / "sets"


# --------------------------------------------------------------------------- data
def load_set(name: str) -> Dict[str, np.ndarray]:
    with np.load(SETS / (name + ".npz"), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def window_u16_torch(q: torch.Tensor) -> torch.Tensor:
    """(B, T, 16) uint8/int tensor -> (B, T*16) int64 u16 payload; same integer arithmetic as frontend.window_u16."""
    flat = q.reshape(q.shape[0], -1).to(torch.int64)
    n = flat.shape[1]
    s = flat.sum(dim=1, keepdim=True)
    d = flat * n - s
    v = 32768 + torch.div(d * 65535, n * S.SPAN_Q, rounding_mode="trunc")
    return v.clamp_(0, 65535)


def to_input(q: torch.Tensor, mean: float, std: float) -> torch.Tensor:
    return (window_u16_torch(q).float() / 65535.0 - mean) / std


def input_stats(q: np.ndarray, n: int = 4000) -> tuple:
    from . import frontend as F
    idx = np.random.default_rng(0).permutation(len(q))[:n]
    x = F.window_float(q[idx])
    return float(x.mean()), float(x.std())


def augment_q(q: torch.Tensor, g: torch.Generator) -> torch.Tensor:
    """Feature-space augmentation on (B, T, 16) q-units (0.4 dB): per-band tilt, small noise, time/band masks, roll."""
    B, T, M = q.shape
    dev = q.device
    x = q.float()
    tilt = (torch.rand(B, 1, M, device=dev, generator=g) - 0.5) * 8.0                       # +-2 dB per band
    x = x + tilt + (torch.rand(B, 1, 1, device=dev, generator=g) - 0.5) * 6.0 \
        + torch.randn(B, T, M, device=dev, generator=g) * 0.6
    mean = x.mean(dim=(1, 2), keepdim=True)
    t0 = torch.randint(0, T - 16, (B, 1, 1), device=dev, generator=g)
    tt = torch.arange(T, device=dev).view(1, T, 1)
    wid = torch.randint(0, 13, (B, 1, 1), device=dev, generator=g)
    x = torch.where((tt >= t0) & (tt < t0 + wid), mean.expand_as(x), x)                     # time mask
    b0 = torch.randint(0, M, (B, 1, 1), device=dev, generator=g)
    bb = torch.arange(M, device=dev).view(1, 1, M)
    x = torch.where((bb == b0) & (torch.rand(B, 1, 1, device=dev, generator=g) < 0.3), mean.expand_as(x), x)   # band mask
    shift = int(torch.randint(-12, 13, (1,), generator=g, device=dev).item())
    if shift:
        x = torch.roll(x, shift, dims=1)
    return x.round().clamp_(0, S.Q_MAX)


# --------------------------------------------------------------------------- generic fit
@dataclass
class FitCfg:
    epochs: int = 20
    lr: float = 3e-3
    batch: int = 128
    mode: str = "float"                  # float | hwaware | qat   (Mamba only)
    weight_decay: float = 1e-4
    label_smoothing: float = 0.05
    aux_weight: float = 1.0
    augment: bool = True
    seed: int = 0


@torch.no_grad()
def predict_torch(model: nn.Module, q: torch.Tensor, mean: float, std: float, bs: int = 256) -> np.ndarray:
    model.eval()
    out = []
    for i in range(0, len(q), bs):
        out.append(model(to_input(q[i:i + bs], mean, std)).argmax(1).cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0, np.int64)


def fit(model: nn.Module, q: np.ndarray, y: np.ndarray, qval: np.ndarray, yval: np.ndarray, mean: float, std: float,
        cfg: FitCfg, device: str = "cuda", log: Callable = print, ckpt_dir: Optional[Path] = None, tag: str = "model") -> Dict:
    torch.manual_seed(cfg.seed)
    g = torch.Generator(device=device)
    g.manual_seed(cfg.seed)
    model.to(device)
    is_mamba = hasattr(model, "layers")
    if is_mamba:
        qat_mod.set_mode(cfg.mode)
    qt = torch.from_numpy(q).to(device)
    yt = torch.from_numpy(y.astype(np.int64)).to(device)
    qv = torch.from_numpy(qval[:3000]).to(device)
    yv = yval[:3000]
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    spe = max(1, len(qt) // cfg.batch)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=cfg.lr, total_steps=cfg.epochs * spe,
                                                pct_start=0.05 if cfg.mode == "qat" else 0.15)
    crit = nn.CrossEntropyLoss(label_smoothing=cfg.label_smoothing)
    start, hist = 1, []
    last = (ckpt_dir / f"{tag}_last.pt") if ckpt_dir else None
    if last is not None and last.exists():
        ck = torch.load(last, map_location=device, weights_only=False)
        if ck.get("cfg") == asdict(cfg):
            model.load_state_dict(ck["model"])
            opt.load_state_dict(ck["opt"])
            sched.load_state_dict(ck["sched"])
            start, hist = ck["epoch"] + 1, ck["hist"]
            log("  resumed %s at epoch %d/%d" % (tag, start, cfg.epochs))
    t0 = time.time()
    for ep in range(start, cfg.epochs + 1):
        model.train()
        perm = torch.randperm(len(qt), device=device, generator=g)
        tl = tc = n = 0
        for i in range(spe):
            idx = perm[i * cfg.batch:(i + 1) * cfg.batch]
            qb = augment_q(qt[idx], g) if cfg.augment else qt[idx]
            logits = model(to_input(qb, mean, std))
            loss = crit(logits, yt[idx])
            if is_mamba and cfg.mode == "hwaware":
                loss = loss + cfg.aux_weight * sum(b.ssm.aux for b in model.layers)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            tl += loss.item() * len(idx)
            tc += (logits.argmax(1) == yt[idx]).sum().item()
            n += len(idx)
        va = float((predict_torch(model, qv, mean, std) == yv).mean())
        rec = dict(epoch=ep, loss=tl / n, train_acc=tc / n, val_acc=va, seconds=time.time() - t0)
        hist.append(rec)
        el = time.time() - t0
        eta = el / (ep - start + 1) * (cfg.epochs - ep)
        log("  %s %s ep %3d/%d  loss %.3f  train %.3f  val %.3f  | %.0fs elapsed, ~%.0fs left"
            % (tag, cfg.mode, ep, cfg.epochs, rec["loss"], rec["train_acc"], va, el, eta))
        if last is not None:
            torch.save(dict(model=model.state_dict(), opt=opt.state_dict(), sched=sched.state_dict(), epoch=ep,
                            hist=hist, cfg=asdict(cfg)), last)
    if is_mamba:
        qat_mod.set_mode("float")
    return dict(history=hist, final_val=hist[-1]["val_acc"] if hist else None, seconds=time.time() - t0)


# --------------------------------------------------------------------------- Mamba pipeline
@dataclass
class MambaCfg:
    name: str = "fault_ssm"
    d_model: int = 64
    n_layers: int = 2
    pool: str = "mean"
    epochs_float: int = 20
    epochs_hwaware: int = 10
    epochs_qat: int = 6
    lr_float: float = 3e-3
    lr_hwaware: float = 1e-3
    lr_qat: float = 3e-4
    batch_float: int = 128
    batch_qat: int = 256
    max_gap: float = 0.02
    min_sim_acc: float = 0.5


def train_mamba(cfg: MambaCfg, q, y, qval, yval, out_dir: Path, log=print, device="cuda") -> Dict:
    from .detectors.ssm import build_mamba
    out_dir = Path(out_dir)
    ck = out_dir / "checkpoints" / cfg.name
    ck.mkdir(parents=True, exist_ok=True)
    mean, std = input_stats(q)
    model = build_mamba(cfg.d_model, cfg.n_layers, cfg.pool)
    log("Mamba %s: %d params | input mean %.4f std %.4f | train %d val %d" % (cfg.name, model.count_params(), mean, std, len(q), len(qval)))
    res = dict(cfg=asdict(cfg), params=model.count_params(), mean=mean, std=std, stages={})
    for stage, ep, lr, bs in (("float", cfg.epochs_float, cfg.lr_float, cfg.batch_float),
                              ("hwaware", cfg.epochs_hwaware, cfg.lr_hwaware, cfg.batch_float),
                              ("qat", cfg.epochs_qat, cfg.lr_qat, cfg.batch_qat)):
        if ep <= 0:
            continue
        pth = ck / (stage + ".pt")
        if pth.exists():
            model.load_state_dict(torch.load(pth, map_location="cpu"))
            log("== %s stage: loaded %s" % (stage, pth))
            continue
        log("== %s stage: %d epochs" % (stage, ep))
        r = fit(model, q, y, qval, yval, mean, std, FitCfg(ep, lr, bs, mode=stage, augment=(stage != "qat")),
                device, log, ck, tag=stage)
        torch.save(model.state_dict(), pth)
        res["stages"][stage] = dict(val_acc=r["final_val"], seconds=r["seconds"])
    model = model.cpu().eval()
    # ---- bit-exact check + gated export
    from .detectors.ssm import SsmDetector
    from . import frontend as F
    bundle = to_bundle(model, mean, std, S.LABELS, cfg.name)
    det = SsmDetector(bundle, "hw")
    ev = slice(0, min(1500, len(qval)))
    hw = float((det.predict_probs(qval[ev]).argmax(1) == yval[ev]).mean())
    fl = float((SsmDetector(bundle, "float").predict_probs(qval[ev]).argmax(1) == yval[ev]).mean())
    out = out_dir / "models" / (cfg.name + ".ouro")
    out.parent.mkdir(exist_ok=True)
    x01 = F.window_float(qval[ev])
    float_acc = res["stages"].get("float", {}).get("val_acc") or fl
    gate = export_gated(model, mean, std, S.LABELS, out, cfg.name, x01, yval[ev], float(float_acc), cfg.min_sim_acc, cfg.max_gap,
                        task="machine_fault_audio", T=S.T, n_mels=S.N_MELS, trained=time.strftime("%Y-%m-%d %H:%M"))
    res["export"] = gate
    res["val_float_exported"], res["val_hw_sim"] = fl, hw
    log("export: %s | float(val) %.3f  exported-float %.3f  bit-exact sim %.3f -> %s"
        % ("ACCEPTED" if gate["ok"] else "REFUSED", float_acc, fl, hw, gate["path"]))
    (out_dir / "results").mkdir(exist_ok=True)
    (out_dir / "results" / (cfg.name + "_train.json")).write_text(json.dumps(res, indent=2))
    return res
