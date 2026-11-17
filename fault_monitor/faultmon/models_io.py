"""Find and load the trained detectors (any may be missing: the app then shows 'not trained yet')."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple

from . import FM_ROOT
from .detectors import CnnDetector, RuleDetector, SsmDetector
from .detectors.base import Detector

MODELS = FM_ROOT / "models"


def find(tag: str = "fault") -> Dict[str, Optional[Path]]:
    c = dict(rule=MODELS / (tag + "_rule.json"), cnn=MODELS / (tag + "_cnn.pt"), cnn_large=MODELS / (tag + "_cnn_large.pt"),
             ssm=MODELS / (tag + "_ssm.ouro"))
    return {k: (v if v.exists() else None) for k, v in c.items()}


def load_all(tag: str = "fault", cnn: str = "cnn", ssm_path: Optional[Path] = None) -> Tuple[Dict[str, Detector], Dict[str, str]]:
    """-> (detectors by key 'rule'|'cnn'|'ssm', {key: problem}) ; only detectors that loaded are returned."""
    p = find(tag)
    if ssm_path:
        p["ssm"] = Path(ssm_path)
    dets: Dict[str, Detector] = {}
    problems: Dict[str, str] = {}
    loaders = (("rule", p["rule"], lambda f: RuleDetector.load(f)),
               ("cnn", p[cnn], lambda f: CnnDetector.load(f, name="CNN" if cnn == "cnn" else "CNN (large)")),
               ("ssm", p["ssm"], lambda f: SsmDetector.load(f, "hw", "SSM (Mamba, Styx FPGA)")))
    for key, path, fn in loaders:
        if path is None:
            problems[key] = "not trained yet (run train_fault_monitor.bat)"
            continue
        try:
            dets[key] = fn(path)
        except Exception as e:                                  # noqa: BLE001
            problems[key] = "%s: %s" % (type(e).__name__, e)
    return dets, problems
