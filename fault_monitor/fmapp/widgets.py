"""Custom-painted widgets of the live dashboard: scrolling spectrogram, detector card, decision timeline."""
from __future__ import annotations

from collections import deque
from typing import Optional

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from faultmon import spec as S, frontend as F
from app.theme import mono_font, palette, ui_font          # v2's theme module

SHOW_FRAMES = 440                                           # ~15 s of spectrogram


def _lut():
    """inferno-like 256-colour table."""
    stops = [(0.0, (8, 8, 24)), (0.25, (70, 20, 110)), (0.5, (190, 60, 80)), (0.75, (245, 140, 40)), (1.0, (252, 245, 160))]
    x = np.linspace(0, 1, 256)
    out = np.zeros((256, 3), np.uint8)
    for c in range(3):
        out[:, c] = np.interp(x, [s[0] for s in stops], [s[1][c] for s in stops])
    return out


LUT = _lut()


def state_style(cls: int, provisional: bool = False):
    """(text, colour) for a class."""
    p = palette()
    if cls <= 0:
        return "NO MACHINE", p["faint"]
    m, fault = S.class_info(cls)
    return "%s · %s" % (m.upper(), "FAULT" if fault else "NORMAL"), (p["bad"] if fault else p["good"])


class SpectrogramView(QWidget):
    """Scrolling log-mel display (low frequencies at the bottom) with the current decision window bracketed."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.buf = np.zeros((SHOW_FRAMES, S.N_MELS), np.float32)
        self.have = 0
        self.lo, self.hi = 40.0, 160.0
        self.level: Optional[float] = None

    def push(self, q: np.ndarray, level: Optional[float]):
        n = len(q)
        if n >= SHOW_FRAMES:
            q = q[-SHOW_FRAMES:]
            n = SHOW_FRAMES
        self.buf = np.roll(self.buf, -n, axis=0)
        self.buf[-n:] = q
        self.have = min(SHOW_FRAMES, self.have + n)
        recent = self.buf[-self.have:]
        lo, hi = np.percentile(recent, 3), np.percentile(recent, 99.7)
        self.lo += 0.05 * (lo - self.lo)
        self.hi += 0.05 * (max(hi, lo + 30) - self.hi)
        self.level = level
        self.update()

    def clear(self):
        self.buf[:] = 0
        self.have = 0
        self.update()

    def paintEvent(self, _):
        p = palette()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.SmoothPixmapTransform, True)
        qp.fillRect(self.rect(), QColor(p["surface"]))
        left, bottom, top, right = 52, 22, 8, 10
        area = QRectF(left, top, self.width() - left - right, self.height() - top - bottom)
        v = np.clip((self.buf - self.lo) / max(self.hi - self.lo, 1.0), 0, 1)
        img = LUT[(v[:, ::-1].T * 255).astype(np.uint8)]                    # (16 bands, frames, 3), band 0 at the bottom
        img = np.ascontiguousarray(img)
        qi = QImage(img.data, img.shape[1], img.shape[0], img.shape[1] * 3, QImage.Format_RGB888)
        qp.drawImage(area, qi)
        # window bracket
        fw = area.width() / SHOW_FRAMES
        wx = area.right() - min(S.T, SHOW_FRAMES) * fw
        qp.setPen(QPen(QColor(p["accent"]), 1.5, Qt.DashLine))
        qp.drawLine(int(wx), int(area.top()), int(wx), int(area.bottom()))
        qp.setFont(ui_font(8))
        qp.setPen(QColor(p["muted"]))
        qp.drawText(int(wx) + 4, int(area.top()) + 11, "decision window %.1f s" % S.window_seconds())
        # axes
        cen = F.band_centres_hz()
        for b in (0, 3, 6, 9, 12, 15):
            y = area.bottom() - (b + 0.5) / S.N_MELS * area.height()
            qp.drawText(QRectF(0, y - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, "%.0f Hz" % cen[b] if cen[b] < 1000 else "%.1fk" % (cen[b] / 1000))
        secs = S.frame_seconds()
        for s in (0, 5, 10):
            x = area.right() - s / secs * fw
            if x > area.left():
                qp.drawText(QRectF(x - 30, area.bottom() + 3, 60, 14), Qt.AlignCenter, "now" if s == 0 else "-%d s" % s)
        if self.have == 0:
            qp.setPen(QColor(p["faint"]))
            qp.setFont(ui_font(11))
            qp.drawText(area, Qt.AlignCenter, "no audio yet")
        qp.end()


class Timeline(QWidget):
    """Last N decisions of one detector as coloured ticks."""

    def __init__(self, n: int = 90):
        super().__init__()
        self.setFixedHeight(22)
        self.items = deque(maxlen=n)
        self.n = n

    def push(self, cls: int):
        self.items.append(cls)
        self.update()

    def clear(self):
        self.items.clear()
        self.update()

    def paintEvent(self, _):
        qp = QPainter(self)
        w = self.width() / self.n
        for i, c in enumerate(self.items):
            x = self.width() - (len(self.items) - i) * w
            qp.fillRect(QRectF(x + 0.5, 2, max(w - 1.0, 1.0), self.height() - 4), QColor(state_style(c)[1]))
        qp.end()


class DetectorCard(QFrame):
    def __init__(self, title: str, runs_on: str, accent_note: str = ""):
        super().__init__()
        self.setObjectName("card")
        self.setMinimumWidth(300)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(6)
        self.title = QLabel(title)
        self.title.setFont(ui_font(13))
        self.title.setStyleSheet("font-weight:600;")
        self.sub = QLabel(runs_on)
        self.sub.setObjectName("caption")
        self.sub.setWordWrap(True)
        self.sub.setMinimumHeight(30)                                      # two lines: keeps the three cards aligned
        self.state = QLabel("—")
        self.state.setFixedHeight(40)                                       # never squeezed into the lines below it
        self.state.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._cls = 0
        self._set_state("—", palette()["faint"])
        self.conf = QLabel("")
        self.conf.setObjectName("caption")
        self.timeline = Timeline()
        self.stats = QLabel("")
        self.stats.setObjectName("caption")
        self.stats.setWordWrap(True)
        self.conf.setWordWrap(True)
        self.note = QLabel(accent_note)
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        for w in (self.title, self.sub, self.state, self.conf, self.timeline, self.stats, self.note):
            lay.addWidget(w)
        lay.addStretch(1)
        self.n = self.active = self.faults = 0
        self.lat_sum = 0.0
        self.lat_n = 0
        self.setMinimumHeight(int(lay.sizeHint().height() * 1.12) + 20)      # room for every line, whatever the window height

    def _set_state(self, text: str, color: str):
        self.state.setText(text)
        self.state.setStyleSheet("color:%s; font-family:'Cascadia Mono','Consolas','DejaVu Sans Mono',monospace; "
                                 "font-size:19px; font-weight:700; background:transparent;" % color)

    def restyle(self):
        """re-apply the theme colours (the theme can change while the window is open)"""
        if self.state.text() == "OFFLINE":
            self._set_state("OFFLINE", palette()["faint"])
        elif self.n:
            text, color = state_style(self._cls)
            self._set_state(self.state.text(), color)
        self.timeline.update()

    def reset(self):
        self.n = self.active = self.faults = self.lat_n = 0
        self.lat_sum = 0.0
        self.timeline.clear()
        self._cls = 0
        if self.state.text() != "OFFLINE":                           # a detector that did not load stays marked
            self._set_state("—", palette()["faint"])
        self.conf.setText("")
        self.stats.setText("")

    def set_unavailable(self, why: str):
        self._set_state("OFFLINE", palette()["faint"])
        self.note.setText(why)

    def update_decision(self, raw_cls: int, stable_cls: int, conf: float, latency_ms: float, provisional: bool, info: str = ""):
        text, color = state_style(stable_cls)
        self._cls = stable_cls
        self._set_state(text + ("  …" if provisional else ""), color)
        self.conf.setText("raw decision: %s  ·  confidence %.0f%%%s" % (S.LABELS[raw_cls], 100 * conf, "  ·  warming up" if provisional else ""))
        self.timeline.push(raw_cls)
        self.n += 1
        self.active += int(stable_cls > 0)
        self.faults += int(S.class_info(stable_cls)[1])
        self.lat_sum += latency_ms
        self.lat_n += 1
        self.stats.setText("%d decisions · active %.0f%% · fault %.0f%% · %.2f ms/decision (avg)%s"
                           % (self.n, 100.0 * self.active / self.n, 100.0 * self.faults / self.n, self.lat_sum / self.lat_n,
                              ("  ·  " + info) if info else ""))


class LevelBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(140, 14)
        self.db = -90.0
        self.warn_db = -6.0                       # red above this

    def set_db(self, db: Optional[float], warn_db: Optional[float] = None):
        if warn_db is not None:
            self.warn_db = warn_db
        if db is not None:
            self.db = db
            self.update()

    def paintEvent(self, _):
        p = palette()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.setBrush(QColor(p["surface2"]))
        qp.setPen(Qt.NoPen)
        qp.drawRoundedRect(self.rect(), 6, 6)
        f = float(np.clip((self.db + 80.0) / 70.0, 0, 1))
        qp.setBrush(QColor(p["bad"] if self.db > self.warn_db else p["accent"]))
        qp.drawRoundedRect(QRectF(0, 0, self.width() * f, self.height()), 6, 6)
        qp.end()
