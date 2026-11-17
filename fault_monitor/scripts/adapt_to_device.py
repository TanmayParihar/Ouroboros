"""Adapt the fault monitor to a new microphone / speaker / room WITHOUT recording any machine.

    python scripts/adapt_to_device.py --calib data/real/<device>.npz --name mydevice [--n-train 60000] [--layers 2]

Input: a calibration recording made with scripts/record_chain.py (or any frames file in the same format): spans of silence and of generic
sounds (speech, ambient, other human sounds, other machines).  Steps (all automatic):

  1  fit the chain profile (response per band + floor shape) from the NON-machine spans only      scripts/fit_channel.py --only-tags ...
  2  simulate the training set through that profile (machine clips, voices and noises come from the public datasets)  make_dataset.py
  3  train CNN + Mamba from scratch on it (about 1 hour on an RTX 4070), export the .ouro            train_all.py --tag <name>

The result is models/<name>_ssm.ouro (+ CNN / rule files): load it with the normal LOADW upload.  Add --dry-run to print the commands only.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

FM = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--calib", required=True, help="chain recording (npz from record_chain.py)")
ap.add_argument("--name", required=True, help="tag of the adapted model set")
ap.add_argument("--n-train", type=int, default=60000)
ap.add_argument("--layers", type=int, default=2)
ap.add_argument("--only-tags", default="speech,human,ambient,foreign")
ap.add_argument("--dry-run", action="store_true")
a = ap.parse_args()

prof = FM / "data" / ("channel_profile_%s.npz" % a.name)
env = dict(os.environ, FM_CHANNEL_PROFILE=str(prof))
steps = [
    [sys.executable, str(FM / "scripts" / "fit_channel.py"), "--real", a.calib, "--only-tags", a.only_tags, "--out", str(prof)],
    [sys.executable, str(FM / "scripts" / "make_dataset.py"), "--n-train", str(a.n_train), "--n-val", "4000", "--n-cond", "120",
     "--workers", "8", "--prefix", a.name + "_"],
    [sys.executable, str(FM / "scripts" / "train_all.py"), "--prefix", a.name + "_", "--tag", a.name, "--layers", str(a.layers)],
]
for s in steps:
    print(">>", " ".join(s))
    if not a.dry_run:
        r = subprocess.run(s, env=env)
        if r.returncode:
            sys.exit(r.returncode)
print("done" if not a.dry_run else "(dry run)")
