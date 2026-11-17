"""Calibration: the bias patch must equal correcting the frames (no audio, no board)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import spec as S, calibrate as K      # noqa: E402


def _bundle():
    pytest.importorskip("torch")
    from faultmon.detectors import build_mamba
    from mineboros.export import to_bundle
    m = build_mamba(32, 2).eval()
    return to_bundle(m, 0.5, 0.075, S.LABELS, "base")


def test_bias_patch_equals_correcting_the_frames():
    from faultmon.detectors import SsmDetector
    b = _bundle()
    rng = np.random.default_rng(0)
    q = rng.integers(60, 200, (6, S.T, S.N_MELS)).astype(np.uint8)
    e = np.array([-10, -7, -5, 0, 2, 0, 0, -1, 1, -3, 0, 2, 5, 5, 7, 6], float)
    base = SsmDetector(b, "float")                                   # float SSM: no LUT rounding in the comparison
    patched = SsmDetector(K.patch_bundle(b, e), "float")
    a = base.net.logits(__import__("faultmon.frontend", fromlist=["x"]).window_u16(K.correct_frames(q, e)))
    c = patched.net.logits(__import__("faultmon.frontend", fromlist=["x"]).window_u16(q))
    assert np.abs(a - c).max() < 0.05 * (np.abs(a).max() + 1e-6) + 0.05          # q-unit rounding only
    assert K.patch_bundle(b, e).meta["calibrated"] is True


def test_zero_offset_changes_nothing():
    b = _bundle()
    p = K.patch_bundle(b, np.zeros(16))
    assert p.crc32 == b.crc32 or np.allclose(b.tensors()[1]["pe_b"], p.tensors()[1]["pe_b"])


def test_measure_response_recovers_a_known_filter():
    rng = np.random.default_rng(1)
    ref = rng.integers(80, 180, (400, S.N_MELS)).astype(np.uint8)
    e = np.linspace(-8, 8, S.N_MELS)
    live = np.clip(ref.astype(float) + e / S.Q_STEP_DB, 0, 250).astype(np.uint8)
    got = K.measure_response(live, ref, skip=0)
    assert np.abs(got - (e - e.mean())).max() < 0.5
