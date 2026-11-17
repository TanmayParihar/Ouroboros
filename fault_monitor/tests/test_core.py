"""Core tests (no trained models, no datasets, no hardware): front end, channel, mixer, protocol, engine, fake board."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import spec as S, frontend as F, channel as C, protocol as P            # noqa: E402
from faultmon.data import SyntheticBank, WindowMaker, CONDITIONS                      # noqa: E402
from faultmon.data.mixer import Recipe, NS                                            # noqa: E402


def sine(f, secs, amp=0.3):
    t = np.arange(int(S.FS * secs)) / S.FS
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


# ------------------------------------------------------------------ front end
def test_frontend_places_a_tone_in_the_right_band_and_level():
    q = F.waveform_to_q(sine(1000, 2.0, 0.5))
    assert q.shape[1] == S.N_MELS and q.dtype == np.uint8
    cen = F.band_centres_hz()
    best = int(np.argmax(q[10].astype(int)))
    assert abs(cen[best] - 1000) < 250
    # +6 dB amplitude -> +6 dB in the band (q units are 0.4 dB)
    q2 = F.waveform_to_q(sine(1000, 2.0, 1.0 * 0.5))
    q1 = F.waveform_to_q(sine(1000, 2.0, 0.5 * 0.5))
    assert abs(int(q2[10, best]) - int(q1[10, best]) - round(6.02 / S.Q_STEP_DB)) <= 2


def test_stream_equals_batch():
    x = np.random.default_rng(0).standard_normal(S.FS * 5).astype(np.float32) * 0.1
    ref = F.waveform_to_q(x)
    fs, out = F.FrameStream(), []
    for i in range(0, len(x), 1777):
        out.append(fs.push(x[i:i + 1777]))
    got = np.concatenate(out)
    assert np.array_equal(got, ref[:len(got)]) and len(got) >= len(ref) - 1


def test_window_normalisation_is_integer_exact_and_gain_invariant():
    rng = np.random.default_rng(1)
    q = rng.integers(40, 200, (3, S.T, S.N_MELS)).astype(np.uint8)
    u = F.window_u16(q)
    assert u.shape == (3, S.T * S.N_MELS) and u.dtype == np.uint16
    # +20 q-units on every value (a gain change) leaves the payload unchanged
    assert np.array_equal(F.window_u16(q + 20), u)
    # the mean maps to 32768 (+-1 from integer truncation)
    assert abs(float(u.astype(np.float64).mean()) - 32768) < 40


def test_torch_window_matches_numpy():
    torch = pytest.importorskip("torch")
    from faultmon.train import window_u16_torch
    q = np.random.default_rng(2).integers(0, 251, (5, S.T, S.N_MELS)).astype(np.uint8)
    assert np.array_equal(window_u16_torch(torch.from_numpy(q)).numpy(), F.window_u16(q).astype(np.int64))


# ------------------------------------------------------------------ channel + mixer
def test_channel_is_bounded_deterministic_and_adds_a_floor():
    x = (np.random.default_rng(0).standard_normal(S.FS * 3) * 0.1).astype(np.float32)
    a = C.apply_channel(x, np.random.default_rng(5))
    b = C.apply_channel(x, np.random.default_rng(5))
    assert np.array_equal(a, b) and np.abs(a).max() <= C.CLIP + 1e-6
    sil = C.apply_channel(None, np.random.default_rng(6), np.zeros(S.FS, np.float32))
    assert sil.std() > 0                                           # the mic floor is there even in silence


def test_recipe_labels():
    assert Recipe().label() == 0 and Recipe(none_kind="speech").label() == 0
    assert Recipe("fan", False).label() == 1 and Recipe("fan", True).label() == 2
    assert Recipe("valve", True).label() == 8 and len(S.LABELS) == S.NUM_CLASSES == 9


def test_every_condition_renders_a_window():
    wm = WindowMaker(SyntheticBank(), "train", seed=3)
    for name, f in CONDITIONS.items():
        d = wm.make(f(1, wm.rng))
        assert d["q"].shape == (S.T, S.N_MELS), name
        assert d["active"] == (d["y"] > 0), name


def test_speech_does_not_change_a_machine_label():
    wm = WindowMaker(SyntheticBank(), "train", seed=4)
    d = wm.make(Recipe("pump", True, "speech", 10.0))
    assert d["y"] == Recipe("pump", True).label()


# ------------------------------------------------------------------ protocol
def test_protocol_lines_roundtrip():
    q = np.arange(16, dtype=np.uint8) * 7
    f = P.parse_line(P.frame_line(41, q))
    assert f.seq == 41 and np.array_equal(f.q, q)
    p = np.array([0.1, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.4, 0.0])
    d = P.parse_line(P.decision_line(300, 2, 50, 91000, 60000, p))
    assert d.seq == 300 and d.cls == 2 and abs(d.conf - 0.5) < 1e-9 and abs(d.probs[7] - 0.4) < 1e-9
    assert P.parse_line("P:patch=1,total=9")[1]["total"] == 9
    assert P.parse_line("[INF] debug text") is None and P.parse_line("F:1:zz") is None


# ------------------------------------------------------------------ engine with random-weight detectors
def _detectors():
    torch = pytest.importorskip("torch")
    from faultmon.detectors import CnnDetector, RuleDetector, SsmDetector, build_mamba, matched_cnn
    from mineboros.export import to_bundle
    m = build_mamba(32, 1).eval()
    bundle = to_bundle(m, 0.5, 0.1, S.LABELS, "test")
    wm = WindowMaker(SyntheticBank(), "train", seed=0)
    ds = [wm.make(Recipe(m, f)) for m in S.MACHINES for f in (False, True) for _ in range(6)]
    ds += [wm.make(Recipe(none_kind="speech")) for _ in range(6)]
    rule = RuleDetector.calibrate(np.stack([d["q"] for d in ds]), np.array([d["y"] for d in ds]), np.array([d["tag"] for d in ds]))
    return dict(rule=rule, cnn=CnnDetector(matched_cnn(m.count_params()), 0.5, 0.1), ssm=SsmDetector(bundle)), bundle


def test_engine_runs_all_three_detectors_on_a_wav_source():
    from faultmon.engine import Engine
    from faultmon.sources import WavSource
    dets, _ = _detectors()
    wave = np.random.default_rng(0).standard_normal(S.FS * 12).astype(np.float32) * 0.05
    events, ended = [], []
    eng = Engine(WavSource(waves=[wave], speed=50.0), dets, on_event=events.append, on_end=lambda: ended.append(1))
    eng.start()
    t0 = time.time()
    while not ended and time.time() - t0 < 60:
        time.sleep(0.1)
    eng.stop()
    assert eng.error is None and ended
    assert events and set(events[0].decisions) == {"rule", "cnn", "ssm"}
    assert events[0].provisional and events[0].window.shape == (S.T, S.N_MELS)
    assert len(eng.frames) == F.n_frames(len(wave))


def test_fake_board_streams_frames_and_decisions_into_the_engine():
    from faultmon.engine import Engine
    from faultmon.sources import BoardSource, FakeBoardTransport
    dets, bundle = _detectors()
    wave = np.random.default_rng(1).standard_normal(S.FS * 14).astype(np.float32) * 0.05
    src = BoardSource(bundle, transport=FakeBoardTransport(wave, dets["ssm"], speed=40.0))
    events = []
    eng = Engine(src, dets, on_event=events.append)
    eng.start()
    t0 = time.time()
    while len(events) < 3 and time.time() - t0 < 60:
        time.sleep(0.1)
    eng.stop()
    assert len(events) >= 3 and events[0].ssm_source == "Styx board"
    # the board decision for a window equals what the simulator says about the same frames
    ev = events[-1]
    assert ev.decisions["ssm"].cls == int(dets["ssm"].predict_probs(ev.window[None])[0].argmax()) or ev.provisional
