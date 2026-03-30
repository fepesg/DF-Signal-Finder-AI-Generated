"""
Main application window.

Layout:
  ┌─────────────────────────────────────────────────────────────────┐
  │  Toolbar: Conectar SDR | Conectar Rotor | Frecuencia | Scan     │
  ├──────────────────────────────┬──────────────────────────────────┤
  │  Espectro + Waterfall        │  Panel rotor + DF                │
  ├──────────────────────────────┤                                  │
  │  Polar DF chart              │                                  │
  ├──────────────────────────────┴──────────────────────────────────┤
  │  Log console                                                    │
  ├─────────────────────────────────────────────────────────────────┤
  │  Status bar                                                     │
  └─────────────────────────────────────────────────────────────────┘
"""

import logging
import os
import sys
import datetime

import numpy as np
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QSplitter, QVBoxLayout, QHBoxLayout,
    QToolBar, QStatusBar, QLabel, QAction, QPushButton, QDoubleSpinBox,
    QGroupBox, QFormLayout, QProgressBar, QTextEdit, QDockWidget,
    QSlider, QComboBox, QSpinBox, QCheckBox, QMessageBox, QSizePolicy,
    QFrame, QGridLayout, QDial, QToolButton, QApplication
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject, QThread
from PyQt5.QtGui import QFont, QColor, QPalette, QIcon

from config import AppConfig
from rotor_controller import RotorController, SimulatedRotor
from sdr_client import SDRClient, SimulatedSDR
from df_engine import DFEngine, ScanState, ScanResult
from scheduler_module import TaskScheduler
from ui.spectrum_widget import SpectrumWidget
from ui.polar_widget import PolarDFWidget
from ui.config_dialog import ConfigDialog
from ui.scheduler_dialog import SchedulerDialog

logger = logging.getLogger(__name__)


# ── Qt signal bridge (emit from any thread → main thread) ────────────────────

class _Bridge(QObject):
    spectrum_ready  = pyqtSignal(np.ndarray, float, float)
    power_updated   = pyqtSignal(float)
    rotor_position  = pyqtSignal(float)
    rotor_status    = pyqtSignal(str)
    sdr_status      = pyqtSignal(str)
    scan_progress   = pyqtSignal(int, int, float, float)
    scan_complete   = pyqtSignal(object)
    scan_aborted    = pyqtSignal()
    error_msg       = pyqtSignal(str)
    log_msg         = pyqtSignal(str)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = AppConfig.load()
        self._bridge = _Bridge()
        self._rotor  = None
        self._sdr    = None
        self._engine = None
        self._scheduler = None

        self.setWindowTitle("DF Signal Finder  –  Radio Direction Finding")
        self.setMinimumSize(1100, 750)

        self._setup_logging()
        self._build_ui()
        self._connect_bridge()
        self._init_backend()
        self._restore_geometry()
        self._start_spectrum_timer()

    # ------------------------------------------------------------------ #
    # Backend init                                                         #
    # ------------------------------------------------------------------ #

    def _init_backend(self):
        # Rotor
        self._rotor = RotorController(self.cfg.rotor)
        self._rotor.on_position = lambda az: self._bridge.rotor_position.emit(az)
        self._rotor.on_status   = lambda s:  self._bridge.rotor_status.emit(s)
        self._rotor.on_error    = lambda e:  self._bridge.error_msg.emit(e)

        # SDR
        self._sdr = SDRClient(self.cfg.sdr)
        self._sdr.on_spectrum     = lambda f, c, b: self._bridge.spectrum_ready.emit(f, c, b)
        self._sdr.on_signal_power = lambda p: self._bridge.power_updated.emit(p)
        self._sdr.on_status       = lambda s: self._bridge.sdr_status.emit(s)
        self._sdr.on_error        = lambda e: self._bridge.error_msg.emit(e)

        # DF engine
        self._engine = DFEngine(self._rotor, self._sdr,
                                self.cfg.df, self.cfg.rotor)
        self._engine.on_scan_start    = self._on_scan_start
        self._engine.on_scan_progress = lambda a, b, c, d: self._bridge.scan_progress.emit(a, b, c, d)
        self._engine.on_scan_complete = lambda r: self._bridge.scan_complete.emit(r)
        self._engine.on_scan_abort    = lambda: self._bridge.scan_aborted.emit()
        self._engine.on_error         = lambda e: self._bridge.error_msg.emit(e)

        # Scheduler
        self._scheduler = TaskScheduler(self._scheduled_scan_callback)
        self._scheduler.start()
        self._scheduler.load_tasks_from_config(self.cfg.scheduler_tasks)

    def _scheduled_scan_callback(self, min_az: float, max_az: float, freq_hz: float):
        """Called from scheduler thread."""
        if freq_hz > 0:
            self._sdr.set_frequency(freq_hz)
        self._engine.start_scan(min_az, max_az)

    # ------------------------------------------------------------------ #
    # UI construction                                                      #
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        self._build_toolbar()
        self._build_central()
        self._build_log_dock()
        self._build_status_bar()

    # ── Toolbar ───────────────────────────────────────────────────────

    def _build_toolbar(self):
        tb = QToolBar("Principal")
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { spacing: 6px; padding: 4px; }")
        self.addToolBar(tb)

        # SDR connect
        self._sdr_btn = QPushButton("📡 Conectar SDR")
        self._sdr_btn.setCheckable(True)
        self._sdr_btn.setFixedWidth(140)
        self._sdr_btn.toggled.connect(self._toggle_sdr)
        tb.addWidget(self._sdr_btn)

        # Simulated SDR
        self._sim_sdr_btn = QPushButton("🔬 SDR Simulado")
        self._sim_sdr_btn.setCheckable(True)
        self._sim_sdr_btn.setFixedWidth(130)
        self._sim_sdr_btn.toggled.connect(self._toggle_sim_sdr)
        tb.addWidget(self._sim_sdr_btn)

        tb.addSeparator()

        # Rotor connect
        self._rotor_btn = QPushButton("🔄 Conectar Rotor")
        self._rotor_btn.setCheckable(True)
        self._rotor_btn.setFixedWidth(140)
        self._rotor_btn.toggled.connect(self._toggle_rotor)
        tb.addWidget(self._rotor_btn)

        # Simulated rotor
        self._sim_rotor_btn = QPushButton("🎮 Rotor Simulado")
        self._sim_rotor_btn.setCheckable(True)
        self._sim_rotor_btn.setFixedWidth(130)
        self._sim_rotor_btn.toggled.connect(self._toggle_sim_rotor)
        tb.addWidget(self._sim_rotor_btn)

        tb.addSeparator()

        # Frequency
        tb.addWidget(QLabel(" Frec: "))
        self._freq_edit = QDoubleSpinBox()
        self._freq_edit.setRange(0.001, 6000)
        self._freq_edit.setDecimals(4)
        self._freq_edit.setSuffix(" MHz")
        self._freq_edit.setValue(self.cfg.sdr.frequency_hz / 1e6)
        self._freq_edit.setFixedWidth(130)
        self._freq_edit.editingFinished.connect(self._set_frequency)
        tb.addWidget(self._freq_edit)

        tb.addSeparator()

        # Scan
        self._scan_btn = QPushButton("▶ INICIAR ESCANEO")
        self._scan_btn.setFixedWidth(160)
        self._scan_btn.setStyleSheet(
            "QPushButton { background:#1a6620; color:white; font-weight:bold; border-radius:4px; }"
            "QPushButton:hover { background:#1e7a26; }"
            "QPushButton:pressed { background:#145218; }")
        self._scan_btn.clicked.connect(self._start_scan)
        tb.addWidget(self._scan_btn)

        self._abort_btn = QPushButton("⏹ ABORTAR")
        self._abort_btn.setFixedWidth(100)
        self._abort_btn.setEnabled(False)
        self._abort_btn.setStyleSheet(
            "QPushButton { background:#661a1a; color:white; font-weight:bold; border-radius:4px; }"
            "QPushButton:hover { background:#7a1e1e; }")
        self._abort_btn.clicked.connect(self._abort_scan)
        tb.addWidget(self._abort_btn)

        tb.addSeparator()

        # Config
        cfg_btn = QPushButton("⚙ Config")
        cfg_btn.setFixedWidth(80)
        cfg_btn.clicked.connect(self._open_config)
        tb.addWidget(cfg_btn)

        # Scheduler
        sched_btn = QPushButton("🕐 Programar")
        sched_btn.setFixedWidth(100)
        sched_btn.clicked.connect(self._open_scheduler)
        tb.addWidget(sched_btn)

    # ── Central widget ─────────────────────────────────────────────────

    def _build_central(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # ── Left: Spectrum + Polar ─────────────────────────────────────
        left_split = QSplitter(Qt.Vertical)

        self._spectrum_widget = SpectrumWidget()
        left_split.addWidget(self._spectrum_widget)

        self._polar_widget = PolarDFWidget()
        left_split.addWidget(self._polar_widget)
        left_split.setSizes([420, 320])

        # ── Right: Control panels ──────────────────────────────────────
        right_panel = QWidget()
        right_panel.setFixedWidth(310)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(4, 0, 0, 0)
        right_layout.setSpacing(6)

        right_layout.addWidget(self._build_rotor_panel())
        right_layout.addWidget(self._build_scan_panel())
        right_layout.addWidget(self._build_result_panel())
        right_layout.addStretch()

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left_split)
        splitter.addWidget(right_panel)
        splitter.setSizes([800, 310])

        main_layout.addWidget(splitter)

    def _build_rotor_panel(self) -> QGroupBox:
        grp = QGroupBox("🔄 Control de Rotor")
        layout = QVBoxLayout(grp)

        # Current position display
        az_row = QHBoxLayout()
        az_row.addWidget(QLabel("Azimut actual:"))
        self._az_label = QLabel("---°")
        self._az_label.setStyleSheet(
            "color:#00ff88; font-size:20px; font-weight:bold; font-family:Consolas;")
        self._az_label.setAlignment(Qt.AlignRight)
        az_row.addWidget(self._az_label)
        layout.addLayout(az_row)

        # Compass dial
        self._compass_dial = QDial()
        self._compass_dial.setRange(0, 3600)   # *10 for 0.1° resolution
        self._compass_dial.setNotchesVisible(True)
        self._compass_dial.setWrapping(True)
        self._compass_dial.setFixedSize(120, 120)
        self._compass_dial.setToolTip("Arrastra para mover el rotor manualmente")
        self._compass_dial.sliderReleased.connect(self._dial_moved)
        layout.addWidget(self._compass_dial, alignment=Qt.AlignCenter)

        # Manual move
        move_row = QHBoxLayout()
        move_row.addWidget(QLabel("Ir a:"))
        self._goto_spin = QDoubleSpinBox()
        self._goto_spin.setRange(0, 360)
        self._goto_spin.setSuffix("°")
        self._goto_spin.setValue(0)
        move_row.addWidget(self._goto_spin)
        goto_btn = QPushButton("→ Mover")
        goto_btn.setFixedWidth(70)
        goto_btn.clicked.connect(self._goto_azimuth)
        move_row.addWidget(goto_btn)
        layout.addLayout(move_row)

        # Range config (quick access – also in full config)
        range_grp = QGroupBox("Rango permitido")
        range_fl = QFormLayout(range_grp)

        self._min_az_spin = QDoubleSpinBox()
        self._min_az_spin.setRange(0, 359)
        self._min_az_spin.setSuffix("°")
        self._min_az_spin.setValue(self.cfg.rotor.min_az)
        self._min_az_spin.valueChanged.connect(self._update_rotor_range)
        range_fl.addRow("Mín:", self._min_az_spin)

        self._max_az_spin = QDoubleSpinBox()
        self._max_az_spin.setRange(1, 360)
        self._max_az_spin.setSuffix("°")
        self._max_az_spin.setValue(self.cfg.rotor.max_az)
        self._max_az_spin.valueChanged.connect(self._update_rotor_range)
        range_fl.addRow("Máx:", self._max_az_spin)

        layout.addWidget(range_grp)

        stop_btn = QPushButton("⛔ PARAR ROTOR")
        stop_btn.setStyleSheet("background:#661a1a; color:white; font-weight:bold;")
        stop_btn.clicked.connect(self._stop_rotor)
        layout.addWidget(stop_btn)

        return grp

    def _build_scan_panel(self) -> QGroupBox:
        grp = QGroupBox("📍 Parámetros de escaneo DF")
        fl = QFormLayout(grp)

        self._scan_min_spin = QDoubleSpinBox()
        self._scan_min_spin.setRange(0, 359)
        self._scan_min_spin.setSuffix("°")
        self._scan_min_spin.setValue(self.cfg.rotor.min_az)
        fl.addRow("Az inicio:", self._scan_min_spin)

        self._scan_max_spin = QDoubleSpinBox()
        self._scan_max_spin.setRange(1, 360)
        self._scan_max_spin.setSuffix("°")
        self._scan_max_spin.setValue(self.cfg.rotor.max_az)
        fl.addRow("Az fin:", self._scan_max_spin)

        self._scan_step_spin = QDoubleSpinBox()
        self._scan_step_spin.setRange(0.5, 45)
        self._scan_step_spin.setSingleStep(0.5)
        self._scan_step_spin.setSuffix("°")
        self._scan_step_spin.setValue(self.cfg.rotor.step_deg)
        fl.addRow("Paso:", self._scan_step_spin)

        self._dwell_spin = QDoubleSpinBox()
        self._dwell_spin.setRange(0.1, 60)
        self._dwell_spin.setSingleStep(0.1)
        self._dwell_spin.setSuffix(" s")
        self._dwell_spin.setValue(self.cfg.rotor.dwell_sec)
        fl.addRow("Tiempo/posición:", self._dwell_spin)

        self._scan_avg_spin = QSpinBox()
        self._scan_avg_spin.setRange(1, 10)
        self._scan_avg_spin.setValue(self.cfg.df.num_scan_averages)
        fl.addRow("Promedios:", self._scan_avg_spin)

        # Progress
        self._scan_progress = QProgressBar()
        self._scan_progress.setValue(0)
        self._scan_progress.setTextVisible(True)
        fl.addRow("Progreso:", self._scan_progress)

        self._scan_status_label = QLabel("En espera")
        self._scan_status_label.setStyleSheet("color:#888;")
        fl.addRow("Estado:", self._scan_status_label)

        return grp

    def _build_result_panel(self) -> QGroupBox:
        grp = QGroupBox("📊 Último resultado DF")
        fl = QFormLayout(grp)

        self._res_bearing_label = QLabel("–")
        self._res_bearing_label.setStyleSheet(
            "color:#ffaa00; font-size:18px; font-weight:bold;")
        fl.addRow("Rumbo señal:", self._res_bearing_label)

        self._res_peak_label = QLabel("–")
        fl.addRow("Potencia pico:", self._res_peak_label)

        self._res_snr_label = QLabel("–")
        fl.addRow("SNR:", self._res_snr_label)

        self._res_noise_label = QLabel("–")
        fl.addRow("Piso de ruido:", self._res_noise_label)

        self._res_valid_label = QLabel("–")
        fl.addRow("Resultado:", self._res_valid_label)

        self._res_time_label = QLabel("–")
        fl.addRow("Hora:", self._res_time_label)

        self._res_duration_label = QLabel("–")
        fl.addRow("Duración:", self._res_duration_label)

        return grp

    def _build_log_dock(self):
        dock = QDockWidget("📝 Consola de eventos", self)
        dock.setAllowedAreas(Qt.BottomDockWidgetArea)

        self._log_text = QTextEdit()
        self._log_text.setReadOnly(True)
        self._log_text.setFont(QFont("Consolas", 9))
        self._log_text.setStyleSheet("background:#070707; color:#cccccc;")
        self._log_text.setMaximumHeight(180)
        dock.setWidget(self._log_text)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)

    def _build_status_bar(self):
        sb = QStatusBar()
        self.setStatusBar(sb)

        self._sdr_status_lbl  = QLabel("SDR: desconectado")
        self._rotor_status_lbl = QLabel("Rotor: desconectado")
        self._scan_state_lbl   = QLabel("Scan: idle")
        self._time_lbl         = QLabel("")

        for lbl in (self._sdr_status_lbl, self._rotor_status_lbl,
                    self._scan_state_lbl):
            sb.addPermanentWidget(lbl)
            sb.addPermanentWidget(_sep())

        sb.addPermanentWidget(self._time_lbl)

        # Clock update
        self._clock_timer = QTimer()
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)

    # ------------------------------------------------------------------ #
    # Signal bridge connections                                            #
    # ------------------------------------------------------------------ #

    def _connect_bridge(self):
        b = self._bridge
        b.spectrum_ready.connect(self._spectrum_widget.update_spectrum)
        b.power_updated.connect(self._spectrum_widget.update_power)
        b.rotor_position.connect(self._on_rotor_position)
        b.rotor_status.connect(self._on_rotor_status)
        b.sdr_status.connect(self._on_sdr_status)
        b.scan_progress.connect(self._on_scan_progress)
        b.scan_complete.connect(self._on_scan_complete)
        b.scan_aborted.connect(self._on_scan_aborted)
        b.error_msg.connect(self._on_error)
        b.log_msg.connect(self._append_log)

    # ------------------------------------------------------------------ #
    # Spectrum timer                                                        #
    # ------------------------------------------------------------------ #

    def _start_spectrum_timer(self):
        self._spec_timer = QTimer()
        self._spec_timer.timeout.connect(self._poll_spectrum)
        self._spec_timer.start(self.cfg.spectrum_update_ms)

    def _poll_spectrum(self):
        """For HTTP-polling fallback when WS is not used."""
        pass   # WS pushes data automatically; timer is a placeholder

    # ------------------------------------------------------------------ #
    # Connection toggles                                                   #
    # ------------------------------------------------------------------ #

    def _toggle_sdr(self, checked: bool):
        if checked:
            # Real SDR
            if self._sim_sdr_btn.isChecked():
                self._sim_sdr_btn.setChecked(False)
            self._sdr = SDRClient(self.cfg.sdr)
            self._sdr.on_spectrum     = lambda f, c, b: self._bridge.spectrum_ready.emit(f, c, b)
            self._sdr.on_signal_power = lambda p: self._bridge.power_updated.emit(p)
            self._sdr.on_status       = lambda s: self._bridge.sdr_status.emit(s)
            self._sdr.on_error        = lambda e: self._bridge.error_msg.emit(e)
            ok = self._sdr.connect()
            if ok:
                self._sdr.start_radio()
                self._sdr_btn.setText("📡 Desconectar SDR")
                self._sdr_btn.setStyleSheet("background:#1a4d1a;")
            else:
                self._sdr_btn.setChecked(False)
                self._sdr_btn.setStyleSheet("")
            self._engine._sdr = self._sdr
        else:
            self._sdr.disconnect()
            self._sdr_btn.setText("📡 Conectar SDR")
            self._sdr_btn.setStyleSheet("")

    def _toggle_sim_sdr(self, checked: bool):
        if checked:
            if self._sdr_btn.isChecked():
                self._sdr_btn.setChecked(False)
            self._sdr = SimulatedSDR(self.cfg.sdr)
            self._sdr.on_spectrum     = lambda f, c, b: self._bridge.spectrum_ready.emit(f, c, b)
            self._sdr.on_signal_power = lambda p: self._bridge.power_updated.emit(p)
            self._sdr.on_status       = lambda s: self._bridge.sdr_status.emit(s)
            self._sdr.on_error        = lambda e: self._bridge.error_msg.emit(e)
            self._sdr.connect()
            self._sim_sdr_btn.setText("🔬 SDR Simulado ✓")
            self._engine._sdr = self._sdr
        else:
            self._sdr.disconnect()
            self._sim_sdr_btn.setText("🔬 SDR Simulado")

    def _toggle_rotor(self, checked: bool):
        if checked:
            if self._sim_rotor_btn.isChecked():
                self._sim_rotor_btn.setChecked(False)
            self._rotor = RotorController(self.cfg.rotor)
            self._rotor.on_position = lambda az: self._bridge.rotor_position.emit(az)
            self._rotor.on_status   = lambda s:  self._bridge.rotor_status.emit(s)
            self._rotor.on_error    = lambda e:  self._bridge.error_msg.emit(e)
            ok = self._rotor.connect()
            if ok:
                self._rotor_btn.setText("🔄 Desconectar Rotor")
                self._rotor_btn.setStyleSheet("background:#1a4d1a;")
            else:
                self._rotor_btn.setChecked(False)
                self._rotor_btn.setStyleSheet("")
            self._engine.rotor = self._rotor
        else:
            self._rotor.disconnect()
            self._rotor_btn.setText("🔄 Conectar Rotor")
            self._rotor_btn.setStyleSheet("")

    def _toggle_sim_rotor(self, checked: bool):
        if checked:
            if self._rotor_btn.isChecked():
                self._rotor_btn.setChecked(False)
            self._rotor = SimulatedRotor(self.cfg.rotor)
            self._rotor.on_position = lambda az: self._bridge.rotor_position.emit(az)
            self._rotor.on_status   = lambda s:  self._bridge.rotor_status.emit(s)
            self._rotor.on_error    = lambda e:  self._bridge.error_msg.emit(e)
            self._rotor.connect()
            self._sim_rotor_btn.setText("🎮 Rotor Simulado ✓")
            self._engine.rotor = self._rotor
        else:
            self._rotor.disconnect()
            self._sim_rotor_btn.setText("🎮 Rotor Simulado")

    # ------------------------------------------------------------------ #
    # Rotor control                                                         #
    # ------------------------------------------------------------------ #

    def _on_rotor_position(self, az: float):
        self._az_label.setText(f"{az:.1f}°")
        self._compass_dial.blockSignals(True)
        self._compass_dial.setValue(int(az * 10) % 3600)
        self._compass_dial.blockSignals(False)
        self._polar_widget.set_rotor_azimuth(az)
        if hasattr(self._sdr, 'set_current_azimuth'):
            self._sdr.set_current_azimuth(az)

    def _on_rotor_status(self, s: str):
        self._rotor_status_lbl.setText(f"Rotor: {s}")
        self._append_log(f"[ROTOR] {s}")

    def _goto_azimuth(self):
        az = self._goto_spin.value()
        if self._rotor and self._rotor.connected:
            self._rotor.move_to(az)
        else:
            self._append_log("⚠ Rotor no conectado")

    def _dial_moved(self):
        az = self._compass_dial.value() / 10.0
        if self._rotor and self._rotor.connected:
            self._rotor.move_to(az)

    def _stop_rotor(self):
        if self._rotor and self._rotor.connected:
            self._rotor.stop()

    def _update_rotor_range(self):
        self.cfg.rotor.min_az = self._min_az_spin.value()
        self.cfg.rotor.max_az = self._max_az_spin.value()
        if self._rotor:
            self._rotor.update_config(self.cfg.rotor)
        self._polar_widget.set_scan_range(self.cfg.rotor.min_az, self.cfg.rotor.max_az)

    # ------------------------------------------------------------------ #
    # SDR control                                                          #
    # ------------------------------------------------------------------ #

    def _set_frequency(self):
        hz = self._freq_edit.value() * 1e6
        self.cfg.sdr.frequency_hz = hz
        if self._sdr and self._sdr.connected:
            self._sdr.set_frequency(hz)

    def _on_sdr_status(self, s: str):
        self._sdr_status_lbl.setText(f"SDR: {s}")
        self._append_log(f"[SDR] {s}")

    # ------------------------------------------------------------------ #
    # Scan control                                                         #
    # ------------------------------------------------------------------ #

    def _start_scan(self):
        if not self._rotor or not self._rotor.connected:
            QMessageBox.warning(self, "Atención", "Conecta el rotor antes de escanear.")
            return
        if not self._sdr or not self._sdr.connected:
            QMessageBox.warning(self, "Atención", "Conecta el SDR antes de escanear.")
            return

        # Apply current UI values to engine
        self.cfg.rotor.min_az            = self._scan_min_spin.value()
        self.cfg.rotor.max_az            = self._scan_max_spin.value()
        self.cfg.rotor.step_deg          = self._scan_step_spin.value()
        self.cfg.rotor.dwell_sec         = self._dwell_spin.value()
        self.cfg.df.num_scan_averages    = self._scan_avg_spin.value()
        self._engine.update_configs(self.cfg.df, self.cfg.rotor)

        self._scan_progress.setValue(0)
        self._scan_status_label.setText("Iniciando...")
        self._scan_btn.setEnabled(False)
        self._abort_btn.setEnabled(True)
        self._engine.start_scan()

    def _abort_scan(self):
        self._engine.abort_scan()

    def _on_scan_start(self):
        self._scan_state_lbl.setText("Scan: en curso")
        self._append_log("▶ Escaneo iniciado")

    def _on_scan_progress(self, step: int, total: int, az: float, power: float):
        pct = int(100 * step / max(1, total))
        self._scan_progress.setValue(pct)
        self._scan_status_label.setText(
            f"Paso {step}/{total}  Az={az:.1f}°  P={power:+.1f}dBFS")

    def _on_scan_complete(self, result: ScanResult):
        self._scan_btn.setEnabled(True)
        self._abort_btn.setEnabled(False)
        self._scan_state_lbl.setText("Scan: completado")
        self._scan_progress.setValue(100)

        if result.valid:
            self._scan_status_label.setText(f"✅ Pico en {result.peak_az:.1f}°")
        else:
            self._scan_status_label.setText(f"⚠ Señal débil (SNR={result.snr_db:.1f}dB)")

        self._res_bearing_label.setText(f"{result.peak_az:.1f}°")
        self._res_peak_label.setText(f"{result.peak_db:+.1f} dBFS")
        self._res_snr_label.setText(f"{result.snr_db:.1f} dB")
        self._res_noise_label.setText(f"{result.noise_db:+.1f} dBFS")
        self._res_valid_label.setText("✅ Válido" if result.valid else "⚠ No válido")
        self._res_time_label.setText(result.timestamp)
        self._res_duration_label.setText(f"{result.scan_duration_sec:.0f} s")

        # Update polar plot
        self._polar_widget.set_scan_result(
            result.azimuths, result.powers_db,
            result.peak_az, result.peak_db)

        self._append_log(
            f"✅ Scan completo: pico a {result.peak_az:.1f}°  "
            f"SNR={result.snr_db:.1f}dB  duración={result.scan_duration_sec:.0f}s")

    def _on_scan_aborted(self):
        self._scan_btn.setEnabled(True)
        self._abort_btn.setEnabled(False)
        self._scan_state_lbl.setText("Scan: abortado")
        self._scan_status_label.setText("Abortado por usuario")
        self._append_log("⏹ Escaneo abortado")

    # ------------------------------------------------------------------ #
    # Config / Scheduler dialogs                                           #
    # ------------------------------------------------------------------ #

    def _open_config(self):
        dlg = ConfigDialog(self.cfg, self)
        if dlg.exec_() == ConfigDialog.Accepted:
            # Propagate new config
            self._update_rotor_range()
            if self._rotor:
                self._rotor.update_config(self.cfg.rotor)
            if self._sdr and hasattr(self._sdr, 'cfg'):
                self._sdr.cfg = self.cfg.sdr
            self._engine.update_configs(self.cfg.df, self.cfg.rotor)
            # Sync UI spinboxes
            self._min_az_spin.setValue(self.cfg.rotor.min_az)
            self._max_az_spin.setValue(self.cfg.rotor.max_az)
            self._scan_step_spin.setValue(self.cfg.rotor.step_deg)
            self._dwell_spin.setValue(self.cfg.rotor.dwell_sec)
            self._freq_edit.setValue(self.cfg.sdr.frequency_hz / 1e6)
            self._append_log("⚙ Configuración actualizada")

    def _open_scheduler(self):
        if not self._scheduler.available:
            QMessageBox.warning(self, "APScheduler no disponible",
                                "Instala APScheduler:\npip install apscheduler")
            return
        dlg = SchedulerDialog(self.cfg, self._scheduler, self)
        dlg.exec_()

    # ------------------------------------------------------------------ #
    # Misc                                                                 #
    # ------------------------------------------------------------------ #

    def _on_error(self, msg: str):
        self._append_log(f"❌ ERROR: {msg}", color="#ff5555")
        self.statusBar().showMessage(f"Error: {msg}", 5000)

    def _append_log(self, msg: str, color: str = "#cccccc"):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        html = f'<span style="color:#555555">[{ts}]</span> ' \
               f'<span style="color:{color}">{msg}</span>'
        self._log_text.append(html)
        # Auto-scroll
        sb = self._log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _update_clock(self):
        self._time_lbl.setText(
            datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S"))

    def _setup_logging(self):
        level = getattr(logging, self.cfg.log_level, logging.INFO)
        handler = _QTextEditLogger(self._bridge)
        handler.setLevel(level)
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(level)

    def _restore_geometry(self):
        if self.cfg.window_geometry:
            try:
                from PyQt5.QtCore import QByteArray
                self.restoreGeometry(
                    QByteArray.fromBase64(self.cfg.window_geometry.encode()))
            except Exception:
                pass

    def closeEvent(self, event):
        # Save geometry
        self.cfg.window_geometry = self.saveGeometry().toBase64().data().decode()
        self.cfg.save()
        # Clean shutdown
        if self._rotor and self._rotor.connected:
            self._rotor.disconnect()
        if self._sdr and self._sdr.connected:
            self._sdr.disconnect()
        if self._scheduler:
            self._scheduler.stop()
        event.accept()


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _sep() -> QLabel:
    lbl = QLabel(" | ")
    lbl.setStyleSheet("color:#444;")
    return lbl


class _QTextEditLogger(logging.Handler):
    """Forwards log records to the main window log panel."""
    def __init__(self, bridge: _Bridge):
        super().__init__()
        self._bridge = bridge
        self.setFormatter(logging.Formatter("%(name)s – %(message)s"))

    def emit(self, record: logging.LogRecord):
        try:
            msg = self.format(record)
            color = {
                logging.DEBUG:    "#666666",
                logging.INFO:     "#aaaaaa",
                logging.WARNING:  "#ffaa00",
                logging.ERROR:    "#ff5555",
                logging.CRITICAL: "#ff0000",
            }.get(record.levelno, "#cccccc")
            self._bridge.log_msg.emit(
                f'<span style="color:{color}">[{record.levelname}] {msg}</span>')
        except Exception:
            pass
