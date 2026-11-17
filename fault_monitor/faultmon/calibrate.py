"""Device calibration: make a trained model work behind a different microphone / speaker / room without retraining.

The acoustic chain colours the spectrum by a fixed amount per band (measured here: about -11 dB at 192 Hz to +6.5 dB at 6 kHz for the
laptop-speaker -> MAX9814 chain).  If that colouring ``e`` (16 values, dB, overall level removed) is known, it can be undone before the
model sees the frames.  Because the model's first layer is linear in the window input, undoing a per-band offset is *exactly* a change of
that layer's bias:

    x = (u16 / 65535 - mean) / std,   u16 = 32768 + (q - mean(q)) * 65535 / SPAN_Q          (SPAN_Q = 300 q-units)
    a band offset of e dB = e / Q_STEP_DB q-units  ->  dx = e / (Q_STEP_DB * SPAN_Q * std)
    pe_b' = pe_b - dx @ pe_w

so a calibrated model is the base model with 16 numbers edited: it goes to the board with the normal LOADW upload (no firmware
change, no new bitstream, no training data).  ``e`` is measured in a short session (``measure_response``): play any reference sound
whose clean spectrum is known (pink noise, a sweep, or a recording that went through the same front end) and compare the average
band profiles; the room's own noise floor can be read from a few seconds of silence (``floor_profile``).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from . import spec as S
from . import MINE_ROOT  # noqa: F401
from ouroboros.bundle import CONFIG_BYTES, ModelBundle      # noqa: E402


def profile_db(q: np.ndarray) -> np.ndarray:
    """mean band level of (…, 16) u8 frames in dB, overall level removed"""
    X = np.asarray(q, np.float32).reshape(-1, S.N_MELS) * S.Q_STEP_DB
    return X.mean(0) - X.mean()


def measure_response(live_q: np.ndarray, reference_q: np.ndarray, skip: int = 45) -> np.ndarray:
    """Per-band colouring of the chain: live profile minus the reference's own (clean) profile.  Both are frame arrays from the same
    front end; ``reference_q`` is what the reference sound gives with no chain at all (faultmon.frontend.waveform_to_q of the file)."""
    return profile_db(live_q[skip:]) - profile_db(reference_q)


def floor_profile(silence_q: np.ndarray, skip: int = 45) -> Dict[str, object]:
    """the room/mic floor from a few seconds of silence: mean-removed shape and absolute mean level (dB)"""
    q = np.asarray(silence_q)[skip:]
    return dict(profile_db=profile_db(q), level_db=float(q.astype(np.float32).mean() * S.Q_STEP_DB - S.Q_OFFSET_DB))


def correct_frames(q: np.ndarray, e_db: np.ndarray) -> np.ndarray:
    """undo a per-band offset in the frame domain (for the CNN / rule-based detectors and for tests)"""
    e = np.asarray(e_db, np.float32) - float(np.mean(e_db))
    return np.clip(np.round(np.asarray(q, np.float32) - (e / S.Q_STEP_DB)[None, None, :]), 0, S.Q_MAX).astype(np.uint8)


def patch_bundle(bundle: ModelBundle, e_db: np.ndarray, name: Optional[str] = None) -> ModelBundle:
    """The base model with the first-layer bias edited so that it behaves as if ``e_db`` had been removed from every window."""
    cfg, tensors = bundle.tensors()
    e = np.asarray(e_db, np.float64) - float(np.mean(e_db))
    std = float(cfg["norm_std"][0])
    dx = e / (S.Q_STEP_DB * S.SPAN_Q * std)                                   # per-band shift of the model input
    t = {k: np.array(v, copy=True) for k, v in tensors.items()}
    t["pe_b"] = (np.asarray(t["pe_b"], np.float64) - dx @ np.asarray(t["pe_w"], np.float64)).astype(np.float32)
    meta = dict(bundle.meta)
    meta.update(calibrated=True, calibration_db=[round(float(v), 2) for v in e], name=name or (str(meta.get("name", "model")) + "_cal"))
    meta.pop("crc32", None)
    return ModelBundle.from_parts(bundle.blob[:CONFIG_BYTES], t, **meta)


def save_calibration(path, e_db, floor: Optional[Dict] = None, note: str = "") -> None:
    d = dict(response_db=[float(v) for v in np.asarray(e_db)], note=note)
    if floor is not None:
        d["floor_profile_db"] = [float(v) for v in floor["profile_db"]]
        d["floor_level_db"] = float(floor["level_db"])
    Path(path).write_text(json.dumps(d, indent=1))


def load_calibration(path) -> Dict[str, np.ndarray]:
    d = json.loads(Path(path).read_text())
    out = {"response_db": np.array(d["response_db"])}
    if "floor_profile_db" in d:
        out["floor_profile_db"], out["floor_level_db"] = np.array(d["floor_profile_db"]), d["floor_level_db"]
    return out
