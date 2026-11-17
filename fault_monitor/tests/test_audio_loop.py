"""The firmware's MIC:1 streaming loop (firmware/overlay/audio_loop.c) run on the host with the hardware stubbed out
(tests/host/audio_harness.c): mic samples in, F:/D:/P:/M: lines out.  Checks the framing, the decision cadence, that
the payload given to the accelerator equals faultmon.frontend.window_u16 of the frames the loop itself produced
(including the tiled warm-up windows), and that every line parses with faultmon.protocol."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import spec as S, frontend as F, protocol as P   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _build(tmp: Path):
    cands = []
    import shutil
    if shutil.which("gcc"):
        cands.append(shutil.which("gcc"))
    for root in ("G:/Xilinx/2025.1/tps/mingw", "C:/Xilinx/2025.1/tps/mingw"):
        cands += sorted((str(p) for p in Path(root).glob("*/win64.o/nt/bin/gcc.exe")), reverse=True)
    out = tmp / "audio_h.dll"
    srcs = [ROOT / "tests/host/audio_harness.c", ROOT / "firmware/overlay/audio_loop.c", ROOT / "firmware/overlay/fe.c"]
    for g in cands:
        env = dict(os.environ, PATH=str(Path(g).parent) + os.pathsep + os.environ["PATH"])
        r = subprocess.run([g, "-O1", "-shared", "-o", str(out)] + [str(s) for s in srcs] +
                           ["-I", str(ROOT / "tests/host/stubs"), "-I", str(ROOT / "firmware/src"), "-I", str(ROOT / "firmware/overlay"), "-lm"],
                           env=env, capture_output=True)
        if r.returncode == 0 and out.exists():
            return out
    return None


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    if not (ROOT / "firmware/src/inference.h").exists():
        pytest.skip("firmware/src not generated (run firmware/patch_firmware.py)")
    out = _build(tmp_path_factory.mktemp("au"))
    if out is None:
        pytest.skip("no working host gcc")
    L = ctypes.CDLL(str(out))
    L.harness_set_audio.argtypes = [ctypes.POINTER(ctypes.c_int16), ctypes.c_long]
    L.harness_output.restype = ctypes.c_void_p
    L.harness_output.argtypes = [ctypes.POINTER(ctypes.c_long)]
    L.harness_payload.restype = ctypes.POINTER(ctypes.c_uint16)
    L.harness_payload.argtypes = [ctypes.c_int]
    return L


def test_stream_framing_cadence_and_payload(lib):
    rng = np.random.default_rng(3)
    t = np.arange(S.FS * 14) / S.FS
    x = 0.15 * np.sin(2 * np.pi * 300 * t) * (1 + 0.5 * np.sin(2 * np.pi * 0.5 * t)) + 0.05 * rng.standard_normal(len(t))
    codes = np.clip(np.round(x * S.ADC_FULL + S.ADC_ZERO), 0, 16383).astype(np.int16)
    lib.harness_set_audio(codes.ctypes.data_as(ctypes.POINTER(ctypes.c_int16)), len(codes))
    assert lib.harness_run() == 0

    n = ctypes.c_long()
    ptr = lib.harness_output(ctypes.byref(n))
    text = ctypes.string_at(ptr, n.value).decode()
    lines = text.strip().split("\n")
    assert lines[-1] == "OK:MIC:0"

    frames, decisions, perf, health = [], [], [], []
    for ln in lines[:-1]:
        m = P.parse_line(ln)
        if isinstance(m, P.BoardFrame):
            assert m.seq == len(frames)
            frames.append(m.q)
        elif isinstance(m, P.BoardDecision):
            decisions.append(m)
        elif isinstance(m, tuple) and m[0] == "P":
            perf.append(m[1])
        elif isinstance(m, tuple) and m[0] == "M":
            health.append(m)
        else:
            pytest.fail("unparsed line from the firmware: %r" % ln)
    frames = np.stack(frames)
    ref = F.waveform_to_q(F.codes_to_float(codes))
    assert len(frames) == len(ref)
    assert np.abs(frames.astype(int) - ref.astype(int)).max() <= 1

    # decisions: first after WARM frames, then every DECIDE_EVERY; each one carries its P: line
    seqs = [d.seq for d in decisions]
    first = S.T // 2 - 1
    assert seqs[0] == first and all(b - a == S.DECIDE_EVERY for a, b in zip(seqs, seqs[1:]))
    assert len(perf) == len(decisions) and "total" in perf[0]
    assert health and health[0][4] == 1                                  # alive flag
    assert decisions[0].conf == pytest.approx(0.6) and abs(decisions[0].probs.sum() - 1.0) < 0.2

    # the payload the accelerator got == window_u16 of the firmware's own frames (warm-up windows are tiled)
    for i, d in enumerate(decisions[:12]):
        k = d.seq + 1
        w = frames[max(0, k - S.T):k]
        if len(w) < S.T:
            w = np.tile(w, (S.T // len(w) + 1, 1))[:S.T]
        got = np.ctypeslib.as_array(lib.harness_payload(i), shape=(S.T * S.N_MELS,))
        assert np.array_equal(got, F.window_u16(w)), "decision %d (seq %d)" % (i, d.seq)
