"""faultmon: live machine-fault monitor on the Ouroboros SSM accelerator (Mamba vs CNN vs rule-based).

Audio comes from the MAX9814 -> Styx XADC chain of ouroboros_6g/mic_test (or the laptop mic / a WAV file),
is turned into 16-band log-mel frames by ONE front end (``frontend``), and every detector sees exactly
those frames.  Reuses the ouroboros_v2 package (bundle format, bit-exact RTL replica, UART transport)
and the MineBoros N=16-state Mamba, QAT and SPEC command.
"""
import sys
from pathlib import Path

FM_ROOT = Path(__file__).resolve().parents[1]
V2_ROOT = FM_ROOT.parents[1]
MINE_ROOT = V2_ROOT / "MineBoros"
for _p in (V2_ROOT, MINE_ROOT):
    if str(_p) not in sys.path:               # makes `import ouroboros` / `import mineboros` work from anywhere
        sys.path.insert(0, str(_p))
