"""Screenshot of the dashboard replaying frames that the board recorded earlier (no audio, no hardware).

    python scripts/ui_replay_shot.py --session results/probe_nm3.npz --span valve_fault --shot results/shot_valve_fault.png
"""
import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import faultmon  # noqa: F401,E402

ap = argparse.ArgumentParser()
ap.add_argument("--session", default="results/probe_nm3.npz")
ap.add_argument("--span", required=True, help="name of the recorded file, e.g. valve_fault")
ap.add_argument("--tag", default="nm")
ap.add_argument("--theme", default="light")
ap.add_argument("--size", default="1240x700")
ap.add_argument("--speed", type=float, default=8.0)
ap.add_argument("--shot", required=True)
a = ap.parse_args()

import numpy as np                                      # noqa: E402
from PySide6.QtCore import QTimer                       # noqa: E402
from PySide6.QtWidgets import QApplication              # noqa: E402
from app.theme import apply_theme, ui_font             # noqa: E402
from faultmon.sources import FrameReplaySource          # noqa: E402
from fmapp.window import Window                         # noqa: E402

z = np.load(a.session, allow_pickle=False)
names = [str(n) for n in z["span_names"]]
i = names.index(a.span)
frames = z["frames"][z["span_start"][i]:z["span_end"][i]]
app = QApplication(sys.argv)
app.setFont(ui_font(10))
apply_theme(app, a.theme)
w = Window(a.tag)
w.resize(*[int(v) for v in a.size.split("x")])
w.src.setCurrentIndex(5)
w.show()
w._override_source = FrameReplaySource(frames, speed=a.speed)
w._toggle()
secs = len(frames) * 512 / 15024 / a.speed + 1.2


def finish():
    w.grab().save(a.shot)
    print({k: c.state.text() for k, c in w.cards.items()}, "->", a.shot)
    app.quit()


QTimer.singleShot(int(secs * 1000), finish)
app.exec()
