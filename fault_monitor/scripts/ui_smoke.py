"""Headless UI smoke test: start the built-in clip, let it run, save a screenshot.

    python scripts/ui_smoke.py [--tag fault] [--source 4] [--secs 12] [--shot results/ui.png]
Source index: 0 board, 1 laptop mic, 2 WAV files, 3 fake board, 4 built-in clip on the PC.
"""
import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import faultmon  # noqa: F401,E402

ap = argparse.ArgumentParser()
ap.add_argument("--tag", default="fault")
ap.add_argument("--source", type=int, default=4)
ap.add_argument("--secs", type=float, default=12.0)
ap.add_argument("--size", default="1240x900")
ap.add_argument("--theme", default="dark")
ap.add_argument("--details", action="store_true")
ap.add_argument("--shot", default=str(Path(__file__).resolve().parents[1] / "results" / "ui_smoke.png"))
a = ap.parse_args()

from PySide6.QtCore import QTimer                      # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402
from app.theme import apply_theme, ui_font            # noqa: E402
from fmapp.window import Window                        # noqa: E402

app = QApplication(sys.argv)
app.setFont(ui_font(10))
apply_theme(app, a.theme)
w = Window(a.tag)
w.resize(*[int(v) for v in a.size.split("x")])
if a.details:
    w.details_btn.setChecked(True)
w.src.setCurrentIndex(a.source)
w.show()
w._toggle()
state = {}


def finish():
    Path(a.shot).parent.mkdir(exist_ok=True)
    w.grab().save(a.shot)
    n = {k: c.n for k, c in w.cards.items()}
    print("decisions per card:", n, "| engine error:", getattr(w.engine, "error", None))
    print({k: c.state.text() for k, c in w.cards.items()})
    w._stop()
    app.quit()
    state["ok"] = all(v > 0 for k, v in n.items() if k in w.dets)


QTimer.singleShot(int(a.secs * 1000), finish)
app.exec()
print("screenshot:", a.shot)
sys.exit(0 if state.get("ok") else 1)
