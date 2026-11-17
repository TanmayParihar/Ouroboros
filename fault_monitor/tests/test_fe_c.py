"""The ARM front end (firmware/overlay/fe.c) against faultmon.frontend, compiled with the host gcc."""
import ctypes
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import spec as S, frontend as F          # noqa: E402

OVERLAY = Path(__file__).resolve().parents[1] / "firmware" / "overlay"


def _build(tmp: Path):
    """Compile fe.c with the first host gcc that can really do it (the MSYS2 one on some machines fails silently)."""
    import os
    cands = [shutil.which("gcc")]
    for root in ("G:/Xilinx/2025.1/tps/mingw", "C:/Xilinx/2025.1/tps/mingw"):
        cands += sorted((str(p) for p in Path(root).glob("*/win64.o/nt/bin/gcc.exe")), reverse=True)
    out = tmp / "fe.dll"
    for g in [c for c in cands if c]:
        env = dict(os.environ, PATH=str(Path(g).parent) + os.pathsep + os.environ["PATH"])
        r = subprocess.run([g, "-O2", "-shared", "-o", str(out), str(OVERLAY / "fe.c"), "-I", str(OVERLAY), "-lm"],
                           env=env, capture_output=True)
        if r.returncode == 0 and out.exists():
            return out
    return None


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    out = _build(tmp_path_factory.mktemp("fe"))
    if out is None:
        pytest.skip("no working host gcc")
    L = ctypes.CDLL(str(out))
    L.fe_init()
    L.fe_frame.argtypes = [ctypes.POINTER(ctypes.c_int16), ctypes.POINTER(ctypes.c_uint8)]
    L.fe_window_u16.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_uint16)]
    return L


def c_frames(lib, codes):
    n = (len(codes) - S.N_FFT) // S.HOP + 1
    out = np.zeros((n, S.N_MELS), np.uint8)
    for i in range(n):
        fr = np.ascontiguousarray(codes[i * S.HOP:i * S.HOP + S.N_FFT], dtype=np.int16)
        q = (ctypes.c_uint8 * S.N_MELS)()
        lib.fe_frame(fr.ctypes.data_as(ctypes.POINTER(ctypes.c_int16)), q)
        out[i] = np.frombuffer(q, np.uint8)
    return out


def test_c_front_end_matches_numpy(lib):
    rng = np.random.default_rng(0)
    t = np.arange(S.FS * 3) / S.FS
    x = 0.2 * np.sin(2 * np.pi * 440 * t) + 0.1 * np.sin(2 * np.pi * 2300 * t) + 0.02 * rng.standard_normal(len(t))
    codes = np.clip(np.round(x * S.ADC_FULL + S.ADC_ZERO), 0, 16383).astype(np.int16)
    got = c_frames(lib, codes)
    ref = F.waveform_to_q(F.codes_to_float(codes))
    assert got.shape == ref.shape
    d = np.abs(got.astype(int) - ref.astype(int))
    assert d.max() <= 1, "max difference %d q-units" % d.max()
    assert (d == 0).mean() > 0.97


def test_c_window_normalisation_is_bit_identical(lib):
    rng = np.random.default_rng(1)
    for n in (S.T, 100, 97):
        rows = rng.integers(0, 251, (n, S.N_MELS)).astype(np.uint8)
        out = np.zeros(S.T * S.N_MELS, np.uint16)
        lib.fe_window_u16(rows.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)), n, S.T, out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint16)))
        tiled = np.tile(rows, (S.T // n + 1, 1))[:S.T]            # the PC-side padding (engine / fake board)
        assert np.array_equal(out, F.window_u16(tiled)), n
