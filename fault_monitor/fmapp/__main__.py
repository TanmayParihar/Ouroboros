"""python -m fmapp [--theme dark|light] [--tag fault] [--cnn cnn|cnn_large] [--ssm path.ouro]"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import faultmon  # noqa: F401,E402  (sets up sys.path for ouroboros_v2 + MineBoros)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", default=None, choices=["dark", "light"], help="default: the last one used (the sun/moon button in the window)")
    ap.add_argument("--tag", default="nm")
    ap.add_argument("--cnn", default="cnn", choices=["cnn", "cnn_large"])
    ap.add_argument("--ssm", default=None)
    ap.add_argument("--shot", default=None, help="save a screenshot after 2 s and exit (for testing)")
    a = ap.parse_args()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from app.theme import apply_theme, ui_font
    from fmapp.window import Window
    app = QApplication(sys.argv)
    app.setFont(ui_font(10))
    from PySide6.QtCore import QSettings
    from app.theme import app_icon
    theme = a.theme or str(QSettings("Ouroboros", "FaultMonitor").value("theme", "dark"))
    apply_theme(app, theme if theme in ("dark", "light") else "dark")
    app.setWindowIcon(app_icon())
    w = Window(a.tag, a.cnn, a.ssm)
    w.show()
    if a.shot:
        def snap():
            w.grab().save(a.shot)
            app.quit()
        QTimer.singleShot(2500, snap)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
