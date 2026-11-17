"""Fit the measured acoustic chain (speaker + room + MAX9814) from a scripts/record_chain.py recording.

    python scripts/fit_channel.py [--real data/real/laptop.npz] [--out data/channel_profile.npz]

For every recorded span the mean log-mel profile (overall level removed) is compared with the same kind of audio
through the plain front end (no channel).  The average difference per band is the chain's response; the spread across
spans says how much of it is the chain and how much is content.  Silence spans give the microphone floor's shape.
faultmon.channel then uses this profile (with random jitter) instead of guessing a loudspeaker.
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S, frontend as F                  # noqa: E402
from faultmon.data.bank import RealBank                                  # noqa: E402
from faultmon.data.mixer import Recipe, WindowMaker                      # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--real", default=str(FM_ROOT / "data" / "real" / "laptop.npz"))
ap.add_argument("--out", default=str(FM_ROOT / "data" / "channel_profile.npz"))
ap.add_argument("--n-clean", type=int, default=60)
ap.add_argument("--only-tags", default="", help="fit from these span kinds only, e.g. speech,human,ambient,foreign (no machine recordings)")
a = ap.parse_args()


def prof(q):
    X = np.asarray(q, np.float32).reshape(-1, S.N_MELS) * S.Q_STEP_DB
    return X.mean(0) - X.mean()


z = np.load(a.real, allow_pickle=False)
fr, name, cls, split, tag, s0, s1 = (z[k] for k in ("frames", "name", "cls", "split", "tag", "start", "end"))
wm = WindowMaker(RealBank(), "train", seed=3)
clean_cache = {}


def clean_ref(i):
    key = (str(name[i]), str(tag[i]))
    if key in clean_cache:
        return clean_cache[key]
    t = str(tag[i])
    if t == "machine":
        m, st = str(name[i]).split()
        r = lambda: Recipe(m, st == "fault", channel=False)                         # noqa: E731
    elif t in ("speech", "human", "ambient", "foreign"):
        r = lambda: Recipe(none_kind=t, played=True, channel=False)                 # noqa: E731
    else:
        return None
    qs = np.stack([wm.make(r())["q"] for _ in range(a.n_clean)])
    clean_cache[key] = prof(qs)
    return clean_cache[key]


rows, resp = [], []
for i in range(len(name)):
    if split[i] != "train" or tag[i] in ("silence", "machine+speech"):
        continue
    if a.only_tags and str(tag[i]) not in a.only_tags.split(","):
        continue
    live = prof(fr[s0[i] + 45:s1[i]])
    ref = clean_ref(i)
    if ref is None:
        continue
    resp.append(live - ref)
    rows.append(str(name[i]))
resp = np.stack(resp)
mean, sd = resp.mean(0), resp.std(0)
sil = [i for i in range(len(name)) if tag[i] == "silence"]
floor = np.mean([prof(fr[s0[i] + 45:s1[i]]) for i in sil], axis=0)
floor_lvl = float(np.mean([fr[s0[i] + 45:s1[i]].astype(float).mean() for i in sil]) * S.Q_STEP_DB - S.Q_OFFSET_DB)
mean = mean - mean.mean()
np.savez(a.out, resp_db=mean, resp_std=sd, floor_prof_db=floor, floor_level_db=floor_lvl, bands_hz=F.band_centres_hz(),
         spans=np.array(rows))
np.set_printoptions(linewidth=200, precision=1, suppress=True)
print("band centres Hz :", F.band_centres_hz().round(0))
print("chain response  :", mean, " dB (overall level removed)")
print("spread over spans:", sd)
print("mic floor shape :", floor, "  level %.1f dB" % floor_lvl)
before = np.sqrt(((resp - resp.mean(1, keepdims=True)) ** 2).mean())
after = np.sqrt(((resp - mean) ** 2).mean())
print("RMS profile mismatch live-vs-clean: %.2f dB without the chain model, %.2f dB with it (%d spans)" % (before, after, len(rows)))
print("wrote", a.out)
