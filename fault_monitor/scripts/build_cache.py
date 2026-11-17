"""Build the waveform cache (int16 at the PL sample rate 15024 Hz) from the downloaded archives.

    python scripts/build_cache.py                  # whatever is present in data/raw
    python scripts/build_cache.py machines speech esc

Reads straight out of the zip / tar (nothing is extracted to disk), resamples, and writes
data/cache/{machine_<type>,speech,esc}.{npy,json}.  Safe to re-run: a part is rebuilt only when its archive is there.
"""
import io
import json
import re
import sys
import tarfile
import time
import zipfile
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                                   # noqa: E402
from faultmon.data.bank import CACHE, esc_group, split_of_name            # noqa: E402

RAW = FM_ROOT / "data" / "raw"


def to_fs(x: np.ndarray, sr: int) -> np.ndarray:
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != S.FS:
        g = gcd(S.FS, sr)
        x = resample_poly(x, S.FS // g, sr // g)
    return np.clip(np.round(x * 32767.0), -32768, 32767).astype(np.int16)


def read(data: bytes):
    x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    return to_fs(x, sr)


class Writer:
    def __init__(self, stem):
        self.stem, self.chunks, self.items, self.pos = stem, [], [], 0

    def add(self, w: np.ndarray, **meta):
        self.items.append(dict(off=self.pos, len=len(w), **meta))
        self.chunks.append(w)
        self.pos += len(w)

    def save(self):
        CACHE.mkdir(parents=True, exist_ok=True)
        np.save(CACHE / (self.stem + ".npy"), np.concatenate(self.chunks))
        (CACHE / (self.stem + ".json")).write_text(json.dumps(self.items))
        print("  wrote %s: %d clips, %.1f min of audio" % (self.stem, len(self.items), self.pos / S.FS / 60), flush=True)


def machines():
    pat = re.compile(r"(normal|anomaly)_id_(\d+)_(\d+)\.wav$")
    for m in S.MACHINES:
        zf = RAW / ("dcase_" + m) / ("dev_data_%s.zip" % m)
        ok = zf.with_name(zf.name + ".ok")
        if not zf.exists() or not ok.exists():
            print("skip %s: %s not (completely) downloaded" % (m, zf.name))
            continue
        w = Writer("machine_" + m)
        t0 = time.time()
        with zipfile.ZipFile(zf) as z:
            names = [n for n in z.namelist() if pat.search(n)]
            for i, n in enumerate(sorted(names)):
                kind, mid, _ = pat.search(n).groups()
                w.add(read(z.read(n)), id=mid, fault=int(kind == "anomaly"), name=Path(n).name,
                      split=split_of_name(Path(n).name), src=n.split("/")[-2] if "/" in n else "")
                if i % 400 == 0:
                    print("  %s %d/%d (%.0fs)" % (m, i, len(names), time.time() - t0), flush=True)
        w.save()


def speech():
    tgz = RAW / "librispeech" / "dev-clean.tar.gz"
    if not tgz.exists():
        print("skip speech: dev-clean.tar.gz missing")
        return
    w = Writer("speech")
    spk = set()
    t0 = time.time()
    with tarfile.open(tgz) as t:
        for mem in t:
            if not mem.name.endswith(".flac"):
                continue
            s = Path(mem.name).name.split("-")[0]
            spk.add(s)
            w.add(read(t.extractfile(mem).read()), spk=s, name=Path(mem.name).name, split="")
            if len(w.items) % 400 == 0:
                print("  speech %d clips (%.0fs)" % (len(w.items), time.time() - t0), flush=True)
    order = sorted(spk, key=lambda s: __import__("zlib").crc32(s.encode()))
    test, val = set(order[:8]), set(order[8:12])                       # speakers never shared between splits
    for it in w.items:
        it["split"] = "test" if it["spk"] in test else "val" if it["spk"] in val else "train"
    w.save()


def esc():
    zf = RAW / "esc50" / "ESC-50-master.zip"
    if not zf.exists():
        print("skip esc: ESC-50-master.zip missing")
        return
    import csv
    w = Writer("esc")
    with zipfile.ZipFile(zf) as z:
        meta = [n for n in z.namelist() if n.endswith("meta/esc50.csv")][0]
        base = meta[: -len("meta/esc50.csv")]
        for row in csv.DictReader(io.TextIOWrapper(z.open(meta), encoding="utf-8")):
            x = read(z.read(base + "audio/" + row["filename"]))
            nz = np.flatnonzero(x)                                             # trim ESC-50's digital-silence padding
            if len(nz) == 0:
                continue
            x = x[nz[0]: nz[-1] + 1]
            if len(x) < int(0.3 * S.FS):
                continue
            fold = int(row["fold"])
            w.add(x, cls=row["category"], fold=fold, group=esc_group(row["category"]), name=row["filename"],
                  split="train" if fold <= 3 else "val" if fold == 4 else "test")
    w.save()


if __name__ == "__main__":
    want = sys.argv[1:] or ["machines", "speech", "esc"]
    for k, f in (("machines", machines), ("speech", speech), ("esc", esc)):
        if k in want:
            print("== " + k, flush=True)
            f()
    print("done")
