"""The SSM detector: the MineBoros N=16-state Mamba on the Ouroboros accelerator.

Two interchangeable backends for the same ``.ouro`` bundle:
  * ``sim``    the bit-exact numpy replica of the board (``mineboros.hwsim.SpecNumpyMamba``): runs anywhere
  * ``board``  the Styx over UART: the ARM firmware computes the frames itself and sends its decision
               (see sources/board.py); this class is then only a container for its info

Model: tokens = frames (patch_size 16 = the 16 mel bands), seq_len = T = 192, mean-pool or last-token pool.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

import numpy as np

from .. import spec as S
from .. import frontend as F
from .. import MINE_ROOT  # noqa: F401  (sys.path)
from mineboros.models import SpectralMamba                  # noqa: E402
from mineboros.hwsim import SpecNumpyMamba                  # noqa: E402
from ouroboros.bundle import ModelBundle                    # noqa: E402
from .base import Detector, softmax


def build_mamba(d_model: int = 64, n_layers: int = 2, pool: str = "mean") -> SpectralMamba:
    return SpectralMamba(n_bands=S.T * S.N_MELS, bpt=S.N_MELS, d_model=d_model, n_layers=n_layers,
                         num_classes=S.NUM_CLASSES, pool=pool)


class SsmDetector(Detector):
    runs_on = "Styx FPGA (bit-exact simulator on the PC)"

    def __init__(self, bundle: ModelBundle, ssm: str = "hw", name: str = "SSM (Mamba)"):
        self.bundle, self.name = bundle, name
        self.net = SpecNumpyMamba(bundle, ssm)
        self.cfg = bundle.config
        if self.cfg["seq_len"] != S.T or self.cfg["patch_dim"] != S.N_MELS or self.cfg["num_classes"] != S.NUM_CLASSES:
            raise ValueError("bundle does not match the audio spec (seq_len %d, patch_dim %d, classes %d)"
                             % (self.cfg["seq_len"], self.cfg["patch_dim"], self.cfg["num_classes"]))

    @classmethod
    def load(cls, path, ssm: str = "hw", name: str = "SSM (Mamba)") -> "SsmDetector":
        return cls(ModelBundle.load(Path(path)), ssm, name)

    def predict_probs(self, q: np.ndarray, batch: int = 64) -> np.ndarray:
        u = F.window_u16(np.asarray(q))
        return np.concatenate([self.net.probs(u[i:i + batch]) for i in range(0, len(u), batch)])

    def info(self) -> Dict:
        c = self.cfg
        n = sum(int(np.prod(v.shape)) for k, v in self.bundle.tensors()[1].items())
        return dict(name=self.name, runs_on=self.runs_on, params=n, state_bytes=2 * c["d_inner"] * c["num_layers"] * 16,
                    window_frames=S.T, blob_bytes=len(self.bundle.blob), crc=f"{self.bundle.crc32:08x}")
