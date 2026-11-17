"""The live dashboard window."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, Optional

import numpy as np
from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from faultmon import FM_ROOT, spec as S
from faultmon import models_io
from faultmon.detectors.base import Detector
from faultmon.engine import Engine, Event
from faultmon.sources import BoardSource, FakeBoardTransport, FrameReplaySource, LaptopMicSource, WavSource, list_input_devices
from app.theme import app_icon, apply_theme, palette, theme_name, ui_font
from app.widgets.bubbles import LogoLabel                   # the pixel-art ouroboros mark (re-tints with the theme)
from .widgets import DetectorCard, LevelBar, SpectrogramView

CARDS = [("rule", "Rule-based", "laptop · numpy · thresholds from normal recordings", ""),
         ("cnn", "CNN", "laptop · PyTorch on the CPU · parameter-matched to the SSM", ""),
         ("ssm", "SSM (Mamba)", "Styx FPGA accelerator · N=16 hidden states", "")]


class Placeholder(Detector):
    """Stands in for the SSM when only the board's own decisions are used (no .ouro on the PC)."""
    name = "SSM (board)"

    def predict_probs(self, q):
        raise RuntimeError("placeholder")

    def info(self):
        return dict(name=self.name, runs_on="Styx FPGA", params="?")


class Bridge(QObject):
    event = Signal(object)
    frames = Signal(object, object)
    text = Signal(str)
    ended = Signal()


def demo_wave(seed: int = 0) -> np.ndarray:
    """Built-in test clip (synthetic sounds, for trying the app without recordings): fan ok, voices, fan fault, silence."""
    from faultmon import synth
    rng = np.random.default_rng(seed)
    parts = [synth.machine("fan", False, rng, 9.0) * 0.1, synth.voice(rng, 6.0) * 0.1, synth.machine("fan", True, rng, 9.0) * 0.1,
             np.zeros(S.FS * 3, np.float32), synth.machine("valve", False, rng, 9.0) * 0.1]
    return np.concatenate(parts).astype(np.float32) + 0.0015 * rng.standard_normal(sum(len(p) for p in parts)).astype(np.float32)


class Window(QMainWindow):
    def __init__(self, tag: str = "nm", cnn: str = "cnn", ssm_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Ouroboros 6G · machine fault monitor")
        self.setWindowIcon(app_icon())
        self.resize(1240, 820)
        self.tag, self.cnn_kind, self.ssm_path = tag, cnn, ssm_path
        self.engine: Optional[Engine] = None
        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        self.bridge.frames.connect(self._on_frames)
        self.bridge.text.connect(self._log)
        self.bridge.ended.connect(self._on_ended)
        self.files = []
        self.dets: Dict[str, Detector] = {}
        self.problems: Dict[str, str] = {}
        self._build()
        self._load_models()
        self.setStyleSheet(self._extra_style())

    @staticmethod
    def _extra_style() -> str:
        p = palette()
        return (
            "QTableWidget {{ background:{surface}; border:1px solid {border}; border-radius:10px; gridline-color:{border}; color:{text}; }}"
            "QTableWidget::item {{ padding:3px 8px; }}"
            "QHeaderView::section {{ background:{surface2}; color:{muted}; border:none; border-bottom:1px solid {border}; padding:5px 8px; font-size:11px; }}"
            "QPlainTextEdit {{ background:{surface}; border:1px solid {border}; border-radius:10px; color:{muted}; padding:4px; }}"
            "QPushButton {{ background:{surface2}; border:1px solid {border}; border-radius:10px; padding:7px 16px; color:{text}; }}"
            "QPushButton:hover {{ background:{hover}; border-color:{accent}; }}"
            "QPushButton:default {{ background:{accent}; border:none; color:{on_accent}; font-weight:600; }}"
            "QPushButton:disabled {{ color:{faint}; }}"
            "QCheckBox {{ color:{muted}; }}"
            "QComboBox {{ padding:6px 10px; background:{surface2}; border:1px solid {border}; border-radius:9px; }}"
        ).format(**p)

    # ------------------------------------------------------------------ ui
    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        scroll = QScrollArea()                                   # a small screen scrolls instead of squeezing the cards
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(root)
        self.setCentralWidget(scroll)
        v = QVBoxLayout(root)
        v.setContentsMargins(20, 14, 20, 12)
        v.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(LogoLabel(44, "brandMark"))
        t = QLabel("Machine fault monitor")
        t.setStyleSheet("font-size:18px;font-weight:600;")
        sub = QLabel("rule-based  ·  CNN  ·  Mamba on the Styx FPGA   —   same microphone, same frames")
        sub.setObjectName("caption")
        tv = QVBoxLayout()
        tv.setSpacing(0)
        tv.addWidget(t)
        tv.addWidget(sub)
        top.addLayout(tv)
        top.addStretch(1)
        self.theme_btn = QPushButton("Light mode" if theme_name() == "dark" else "Dark mode")
        self.theme_btn.setToolTip("Switch between dark and light theme")
        self.theme_btn.setMinimumWidth(104)
        self.theme_btn.clicked.connect(self._toggle_theme)
        self.level = LevelBar()
        self.level_lbl = QLabel("level")
        self.level_lbl.setObjectName("caption")
        top.addWidget(self.level_lbl)
        top.addWidget(self.level)
        top.addWidget(self.theme_btn)
        v.addLayout(top)

        ctl = QHBoxLayout()
        self.src = QComboBox()
        self.src.addItems(["Styx board (MAX9814 microphone)", "Laptop microphone", "WAV file(s)",
                           "Demo: fake board, built-in clip (no hardware)", "Demo: built-in clip on the PC",
                           "Replay a saved session (.npz, no audio)"])
        self.src.currentIndexChanged.connect(self._src_changed)
        self.port = QComboBox()
        self.port.setMinimumWidth(190)
        self.dev = QComboBox()
        self.dev.setMinimumWidth(190)
        self.pick = QPushButton("Choose WAV…")
        self.pick.clicked.connect(self._pick)
        self.chan = QCheckBox("simulate phone speaker")
        self.loop = QCheckBox("loop")
        self.aloud = QCheckBox("play aloud")
        self.go = QPushButton("Start")
        self.go.setDefault(True)
        self.go.clicked.connect(self._toggle)
        self.save = QPushButton("Save session")
        self.save.clicked.connect(self._save)
        self.save.setEnabled(False)
        for w in (self.src, self.port, self.dev, self.pick, self.chan, self.loop, self.aloud):
            ctl.addWidget(w)
        ctl.addStretch(1)
        ctl.addWidget(self.save)
        ctl.addWidget(self.go)
        v.addLayout(ctl)

        self.spec = SpectrogramView()
        sf = QFrame()
        sf.setObjectName("card")
        sl = QVBoxLayout(sf)
        sl.setContentsMargins(10, 10, 10, 10)
        cap = QLabel("MICROPHONE · 16-BAND LOG-MEL (what all three detectors see)")
        cap.setObjectName("cardLabel")
        sl.addWidget(cap)
        sl.addWidget(self.spec)
        v.addWidget(sf)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.cards: Dict[str, DetectorCard] = {}
        for key, title, sub_, note in CARDS:
            c = DetectorCard(title, sub_, note)
            self.cards[key] = c
            row.addWidget(c, 1)
        v.addLayout(row)

        self.details_btn = QPushButton("Details ▸")
        self.details_btn.setCheckable(True)
        self.details_btn.setFixedWidth(110)
        self.details = QWidget()
        dv = QVBoxLayout(self.details)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(8)
        self.details.setVisible(False)
        self.details_btn.toggled.connect(lambda on: (self.details.setVisible(on), self.details_btn.setText("Details ▾" if on else "Details ▸")))
        v.addWidget(self.details_btn)
        v.addWidget(self.details)

        self.table = QTableWidget(3, 6)
        self.table.setHorizontalHeaderLabels(["Detector", "Runs on", "Parameters", "Memory between windows", "Window", "Last decision"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setFixedHeight(130)
        dv.addWidget(self.table)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        self.log.setFixedHeight(80)
        self.log.setStyleSheet("font-family:Consolas,monospace;font-size:11px;")
        dv.addWidget(self.log)
        self.status = QLabel("idle")
        self.status.setObjectName("caption")
        v.addWidget(self.status)
        v.addStretch(1)
        self._refresh_ports()
        self._src_changed()

    def _toggle_theme(self):
        name = "light" if theme_name() == "dark" else "dark"
        apply_theme(QApplication.instance(), name)
        self.setStyleSheet(self._extra_style())
        self.theme_btn.setText("Light mode" if name == "dark" else "Dark mode")
        for c in self.cards.values():
            c.restyle()
        self.spec.update()
        self.level.update()
        try:
            QSettings("Ouroboros", "FaultMonitor").setValue("theme", name)
        except Exception:                                       # noqa: BLE001
            pass

    def _refresh_ports(self):
        from faultmon.sources.board import list_ports
        self.port.clear()
        self.port.addItem("auto")
        for dev, desc in list_ports():
            self.port.addItem("%s  (%s)" % (dev, desc), dev)
        self.dev.clear()
        try:
            for i, n, sr in list_input_devices():
                self.dev.addItem("%s (%d Hz)" % (n, sr), i)
        except Exception as e:                                  # noqa: BLE001
            self.dev.addItem("no audio input (%s)" % e, None)

    def _src_changed(self):
        i = self.src.currentIndex()
        self.port.setVisible(i == 0)
        self.dev.setVisible(i == 1)
        self.pick.setVisible(i in (2, 3, 5))
        self.chan.setVisible(i in (2, 3, 4))
        self.loop.setVisible(i in (2, 4))
        self.aloud.setVisible(i in (2, 4))

    def _pick(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Choose audio", str(FM_ROOT), "Audio (*.wav *.flac *.ogg)")
        if fs:
            self.files = fs
            self.pick.setText("%d file(s)" % len(fs))

    # ------------------------------------------------------------------ models
    def _load_models(self):
        self.dets, self.problems = models_io.load_all(self.tag, self.cnn_kind, self.ssm_path)
        for key, card in self.cards.items():
            if key in self.problems:
                card.set_unavailable(self.problems[key])
        for r, (key, title, *_rest) in enumerate(CARDS):
            d = self.dets.get(key)
            inf = d.info() if d else {}
            vals = [inf.get("name", title), inf.get("runs_on", "—"), str(inf.get("params", "—")),
                    "%s B" % inf["state_bytes"] if "state_bytes" in inf else "—",
                    "%.1f s (%d frames)" % (S.window_seconds(), S.T), "—"]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(str(val)))
        self._log("models: " + ", ".join(self.dets) + (" | not loaded: " + "; ".join("%s: %s" % kv for kv in self.problems.items()) if self.problems else ""))

    # ------------------------------------------------------------------ run
    def _make_source(self):
        if getattr(self, "_override_source", None) is not None:      # tests / scripted screenshots
            return self._override_source
        i = self.src.currentIndex()
        if i == 0:
            from ouroboros.bundle import ModelBundle
            bundle = None
            sp = models_io.find(self.tag)["ssm"] or (Path(self.ssm_path) if self.ssm_path else None)
            if sp and Path(sp).exists():
                bundle = ModelBundle.load(Path(sp))
            return BoardSource(bundle=bundle, port=self.port.currentData() or "auto", log=self._log_t)
        if i == 1:
            if self.dev.currentData() is None:
                raise RuntimeError("no audio input device")
            return LaptopMicSource(self.dev.currentData())
        if i == 2:
            if not self.files:
                self._pick()
            if not self.files:
                raise RuntimeError("choose at least one audio file")
            return WavSource(self.files, channel=self.chan.isChecked(), loop=self.loop.isChecked(), speaker=self.aloud.isChecked())
        if i == 3:
            if "ssm" not in self.dets:
                raise RuntimeError("the fake board needs the trained SSM model (models/%s_ssm.ouro)" % self.tag)
            from faultmon.sources.audio import WavSource as W
            wave = np.concatenate([W.load(f, self.chan.isChecked()) for f in self.files]) if self.files else demo_wave()
            return BoardSource(bundle=None, transport=FakeBoardTransport(wave, self.dets["ssm"]))
        if i == 5:
            if not self.files or not str(self.files[0]).endswith(".npz"):
                fs, _ = QFileDialog.getOpenFileNames(self, "Choose a saved session", str(FM_ROOT / "results"), "Session (*.npz)")
                self.files = fs
            if not self.files:
                raise RuntimeError("choose a saved session (.npz with a 'frames' array)")
            with np.load(self.files[0], allow_pickle=False) as z:
                return FrameReplaySource(z["frames"], speed=1.0, loop=self.loop.isChecked())
        return WavSource(waves=[demo_wave()], channel=self.chan.isChecked(), loop=self.loop.isChecked(), speaker=self.aloud.isChecked())

    def _toggle(self):
        if self.engine:
            self._stop()
            return
        try:
            src = self._make_source()
            dets = dict(self.dets)
            if src.has_board and "ssm" not in dets:
                dets["ssm"] = Placeholder()
            if not dets:
                raise RuntimeError("no trained detector found in models/ - run train_fault_monitor.bat first")
            for c in self.cards.values():
                c.reset()
            self.spec.clear()
            self.engine = Engine(src, dets, "ssm", on_event=self.bridge.event.emit, on_frames=self.bridge.frames.emit,
                                 on_text=self.bridge.text.emit, on_end=self.bridge.ended.emit)
            self.engine.start()
        except Exception as e:                                  # noqa: BLE001
            self.engine = None
            QMessageBox.warning(self, "Cannot start", str(e))
            return
        self.go.setText("Stop")
        self.save.setEnabled(False)
        self.status.setText("listening · %s" % self.engine.src.name)
        self._t_start = time.time()

    def _stop(self):
        if self.engine:
            self.engine.stop()
        self.go.setText("Start")
        self.save.setEnabled(bool(self.engine and self.engine.events))
        self.status.setText("stopped")
        self._last_engine = self.engine
        self.engine = None

    def _on_ended(self):
        if self.engine:
            self._log("source finished")
            self._stop()

    def _save(self):
        e = getattr(self, "_last_engine", None)
        if not e:
            return
        out = FM_ROOT / "results" / ("session_%s.npz" % time.strftime("%Y%m%d_%H%M%S"))
        out.parent.mkdir(exist_ok=True)
        e.save(out)
        self._log("saved " + str(out))

    # ------------------------------------------------------------------ events
    def _on_frames(self, q, level):
        self.spec.push(q, level)
        from_board = level is None and len(q) > 0                 # the board streams frames, not audio: use the mean band level
        if from_board:
            level = float(np.mean(q)) * S.Q_STEP_DB - S.Q_OFFSET_DB
        self.level.set_db(level, warn_db=-26.0 if from_board else -6.0)
        if level is not None:
            if from_board:
                hint = "  too loud: lower the volume" if level > -26 else ("  too quiet" if level < -40 else "  good")
                self.level_lbl.setText("mic %.0f dB%s" % (level, hint))
            else:
                self.level_lbl.setText("%.0f dBFS" % level)

    def _on_event(self, ev: Event):
        for key, d in ev.decisions.items():
            card = self.cards.get(key)
            if card:
                info = ""
                if key == "ssm":
                    info = "decided on the " + ev.ssm_source
                    if ev.perf:
                        info += " (ARM %.0f ms + PL %.0f ms)" % ((ev.perf.get("total", 0) - ev.perf.get("ssm_wait", 0) - ev.perf.get("ssm_drain", 0) - ev.perf.get("ssm_feed", 0)) / 1000.0,
                                                                  (ev.perf.get("ssm_wait", 0) + ev.perf.get("ssm_drain", 0) + ev.perf.get("ssm_feed", 0)) / 1000.0)
                card.update_decision(d.cls, ev.stable[key], d.confidence, d.latency_ms, ev.provisional, info)
        for r, (key, *_r) in enumerate(CARDS):
            if key in ev.decisions:
                d = ev.decisions[key]
                self.table.setItem(r, 5, QTableWidgetItem("%s  (%.0f%%, %.2f ms)" % (d.label, 100 * d.confidence, d.latency_ms)))
        n = ev.n_frames
        self.status.setText("listening · %.0f s of audio · %d decisions" % (n * S.frame_seconds(), len(self.engine.events) if self.engine else 0))

    def _log(self, s: str):
        self.log.appendPlainText(s)

    def _log_t(self, s: str):
        self.bridge.text.emit(s)

    def closeEvent(self, e):
        if self.engine:
            self._stop()
        super().closeEvent(e)
