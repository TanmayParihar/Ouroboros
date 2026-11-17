"""Download the datasets (resumable; several connections per file).

    python scripts/download_data.py              # everything missing
    python scripts/download_data.py dcase        # only the DCASE machine zips

Sources (licences are the datasets' own, research use):
  DCASE-2020 Task 2 dev set, Zenodo 3678171 (CC BY-NC-SA 4.0): dev_data_{fan,pump,slider,valve}.zip  1.4 + 1.0 + 1.0 + 1.0 GB
  LibriSpeech dev-clean, openslr.org/12 (CC BY 4.0): dev-clean.tar.gz                                   337 MB
  ESC-50, github.com/karolpiczak/ESC-50 (CC BY-NC 3.0): ESC-50-master.zip                               ~600 MB
Files land in data/raw/<name>/ ; a finished file is never downloaded again, an interrupted one resumes.
"""
import sys
import threading
import time
import urllib.request
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
Z = "https://zenodo.org/records/3678171/files/%s?download=1"
FILES = [
    ("dcase", "dcase_valve", "dev_data_valve.zip", Z % "dev_data_valve.zip"),
    ("dcase", "dcase_slider", "dev_data_slider.zip", Z % "dev_data_slider.zip"),
    ("dcase", "dcase_pump", "dev_data_pump.zip", Z % "dev_data_pump.zip"),
    ("dcase", "dcase_fan", "dev_data_fan.zip", Z % "dev_data_fan.zip"),
    ("speech", "librispeech", "dev-clean.tar.gz", "https://www.openslr.org/resources/12/dev-clean.tar.gz"),
    ("esc", "esc50", "ESC-50-master.zip", "https://github.com/karoldvl/ESC-50/archive/master.zip"),
]
UA = {"User-Agent": "Mozilla/5.0 fault_monitor-downloader"}
CONN = 6


def size_of(url):
    req = urllib.request.Request(url, headers=dict(UA, Range="bytes=0-0"))
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range")
        return int(cr.split("/")[1]) if cr else int(r.headers.get("Content-Length", 0))


def fetch_part(url, path, start, end, prog, idx):
    """Download bytes [start, end] into the .part file at the right offset, resuming from what is already there."""
    done = prog[idx]
    while start + done <= end:
        try:
            req = urllib.request.Request(url, headers=dict(UA, Range="bytes=%d-%d" % (start + done, end)))
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "r+b") as f:
                f.seek(start + done)
                while True:
                    b = r.read(1 << 18)
                    if not b:
                        break
                    f.write(b)
                    done += len(b)
                    prog[idx] = done
        except Exception as e:                                   # noqa: BLE001
            time.sleep(3)
    prog[idx] = end - start + 1


def download(group, d, name, url):
    out = RAW / d
    out.mkdir(parents=True, exist_ok=True)
    final = out / name
    if final.exists() and (out / (name + ".ok")).exists():
        print("have", name)
        return
    total = size_of(url)
    part = out / (name + ".part")
    if not part.exists() or part.stat().st_size != total:
        with open(part, "wb") as f:
            f.truncate(total)
    # equal ranges; chunk i resumes from the progress file written next to the part
    n = CONN
    bounds = [(total * i // n, total * (i + 1) // n - 1) for i in range(n)]
    pf = out / (name + ".progress")
    prog = [0] * n
    if pf.exists():
        try:
            prog = [int(v) for v in pf.read_text().split()]
        except ValueError:
            pass
        if len(prog) != n:
            prog = [0] * n
    th = [threading.Thread(target=fetch_part, args=(url, part, s, e, prog, i), daemon=True) for i, (s, e) in enumerate(bounds)]
    t0, got0 = time.time(), sum(prog)
    for t in th:
        t.start()
    while any(t.is_alive() for t in th):
        time.sleep(5)
        pf.write_text(" ".join(map(str, prog)))
        got = sum(prog)
        rate = (got - got0) / max(time.time() - t0, 1)
        print("  %-22s %5.1f%%  %6.0f kB/s  eta %4.0f min" % (name, 100.0 * got / total, rate / 1e3, (total - got) / max(rate, 1) / 60), flush=True)
    part.replace(final)
    (out / (name + ".ok")).write_text(str(total))
    pf.unlink(missing_ok=True)
    print("done", name, total)


if __name__ == "__main__":
    want = sys.argv[1:] or ["dcase", "speech", "esc"]
    for g, d, n, u in FILES:
        if g in want:
            download(g, d, n, u)
    print("ALL DONE")
