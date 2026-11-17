"""The CNN baseline: a small 2-D CNN over the (time x mel) window, run on the laptop (PyTorch, no FPGA).

``matched_cnn`` picks the width whose parameter count is closest to the Mamba's, so the comparison is at equal
size; ``cnn_large`` is a 4x bigger reference to show what extra capacity buys.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import torch
import torch.nn as nn

from .. import spec as S
from .. import frontend as F
from .base import Detector, softmax


class CNN2D(nn.Module):
    """4 stride-2 3x3 conv blocks (BN + ReLU) over (T, 16) -> global average pool -> linear."""

    def __init__(self, width: int = 16, num_classes: int = S.NUM_CLASSES, n_blocks: int = 4):
        super().__init__()
        chans = [width, width, 2 * width, 2 * width, 2 * width][:n_blocks]
        layers, cin = [], 1
        for i, c in enumerate(chans):
            layers += [nn.Conv2d(cin, c, 3, stride=(2, 1) if i == 0 else 2, padding=1, bias=False),
                       nn.BatchNorm2d(c), nn.ReLU(inplace=True)]
            cin = c
        self.features = nn.Sequential(*layers)
        self.head = nn.Linear(cin, num_classes)
        self.width, self.n_blocks = width, n_blocks

    def forward(self, x):
        """x: (B, T*16) normalised, or (B, T, 16)."""
        x = x.reshape(x.shape[0], 1, S.T, S.N_MELS)
        return self.head(self.features(x).mean(dim=(2, 3)))

    def count_params(self) -> int:
        return sum(p.numel() for p in self.parameters())


def matched_cnn(target_params: int, num_classes: int = S.NUM_CLASSES) -> CNN2D:
    best, err = None, 1 << 60
    for nb in (3, 4, 5):
        for w in range(4, 96):
            m = CNN2D(w, num_classes, nb)
            e = abs(m.count_params() - target_params)
            if e < err:
                best, err = m, e
    return best


def cnn_large(num_classes: int = S.NUM_CLASSES) -> CNN2D:
    return CNN2D(32, num_classes, 4)


class CnnDetector(Detector):
    runs_on = "laptop (PyTorch)"

    def __init__(self, model: CNN2D, mean: float, std: float, device: Optional[str] = None, name: str = "CNN"):
        self.model, self.mean, self.std, self.name = model.eval(), mean, std, name
        self.device = device or "cpu"                   # live inference on the CPU: a fair, no-GPU baseline
        self.model.to(self.device)

    @torch.no_grad()
    def predict_probs(self, q: np.ndarray) -> np.ndarray:
        x = torch.from_numpy(F.window_float(np.asarray(q)).reshape(len(q), -1)).to(self.device)
        return softmax(self.model((x - self.mean) / self.std).cpu().numpy().astype(np.float64))

    def info(self):
        return dict(name=self.name, runs_on=self.runs_on, params=self.model.count_params(),
                    state_bytes=0, window_frames=S.T)

    @classmethod
    def load(cls, path, device=None, name="CNN"):
        ck = torch.load(path, map_location="cpu", weights_only=False)
        m = CNN2D(ck["width"], S.NUM_CLASSES, ck["n_blocks"])
        m.load_state_dict(ck["state"])
        return cls(m, ck["mean"], ck["std"], device, name)

    @staticmethod
    def save(model: CNN2D, mean: float, std: float, path, **meta):
        torch.save(dict(state=model.state_dict(), width=model.width, n_blocks=model.n_blocks, mean=mean, std=std, **meta), path)
