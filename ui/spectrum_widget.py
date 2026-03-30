"""
Spectrum Analyzer Widget
  - Real-time FFT display (line plot)
  - Peak hold
  - Configurable reference level and dB/div
  - Waterfall display (time-frequency)
  - Frequency markers
"""

import numpy as np
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QSlider, QPushButton, QComboBox, QSizePolicy,
                              QCheckBox, QDoubleSpinBox, QGroupBox)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor

try:
    import pyqtgraph as pg
    PYQTGRAPH_OK = True
except ImportError:
    PYQTGRAPH_OK = False


class SpectrumWidget(QWidget):
    """Real-time spectrum analyzer with waterfall."""

    signal_power_updated = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fft_data: np.ndarray = np.full(2048, -120.0)
        self._peak_hold: np.ndarray = np.full(2048, -120.0)
        self._centre_freq: float = 145e6
        self._bandwidth: float = 2.4e6
        self._peak_enabled: bool = True
        self._waterfall_data: np.ndarray = np.full((200, 2048), -120.0)
        self._wf_line: int = 0
        self._ref_level: float = 0.0
        self._db_range: float = 100.0

        self._setup_ui()

    # ------------------------------------------------------------------ #
    # UI setup                                                             #
    # ------------------------------------------------------------------ #

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        if not PYQTGRAPH_OK:
            layout.addWidget(QLabel("⚠  pyqtgraph no instalado.\n"
                                     "Ejecuta: pip install pyqtgraph"))
            return

        pg.setConfigOptions(antialias=False, useOpenGL=False)

        # ── Top controls ──────────────────────────────────────────────
        ctrl = QHBoxLayout()

        ctrl.addWidget(QLabel("Ref:"))
        self._ref_spin = QDoubleSpinBox()
        self._ref_spin.setRange(-200, 20)
        self._ref_spin.setValue(self._ref_level)
        self._ref_spin.setSuffix(" dBFS")
        self._ref_spin.setFixedWidth(100)
        self._ref_spin.valueChanged.connect(self._on_ref_changed)
        ctrl.addWidget(self._ref_spin)

        ctrl.addWidget(QLabel("Rango:"))
        self._range_combo = QComboBox()
        for v in [50, 80, 100, 120, 150]:
            self._range_combo.addItem(f"{v} dB", v)
        self._range_combo.setCurrentIndex(2)
        self._range_combo.currentIndexChanged.connect(self._on_range_changed)
        ctrl.addWidget(self._range_combo)

        self._peak_cb = QCheckBox("Peak Hold")
        self._peak_cb.setChecked(True)
        self._peak_cb.toggled.connect(self._on_peak_toggled)
        ctrl.addWidget(self._peak_cb)

        self._peak_reset_btn = QPushButton("Reset Peak")
        self._peak_reset_btn.setFixedWidth(90)
        self._peak_reset_btn.clicked.connect(self._reset_peak)
        ctrl.addWidget(self._peak_reset_btn)

        ctrl.addStretch()
        self._freq_label = QLabel("145.000 MHz")
        self._freq_label.setStyleSheet("color:#88ff88; font-weight:bold;")
        ctrl.addWidget(self._freq_label)

        layout.addLayout(ctrl)

        # ── Spectrum plot ─────────────────────────────────────────────
        self._spectrum_plot = pg.PlotWidget(background="#0a0a0a")
        self._spectrum_plot.setMinimumHeight(200)
        self._spectrum_plot.showGrid(x=True, y=True, alpha=0.3)
        self._spectrum_plot.setLabel("left", "Potencia", units="dBFS")
        self._spectrum_plot.setLabel("bottom", "Frecuencia", units="Hz")
        self._spectrum_plot.setYRange(-120, 0)

        self._spectrum_curve = self._spectrum_plot.plot(
            pen=pg.mkPen(color=(0, 200, 255), width=1.5))
        self._peak_curve = self._spectrum_plot.plot(
            pen=pg.mkPen(color=(255, 80, 80), width=1, style=Qt.DashLine))

        # Signal marker (vertical line)
        self._marker_line = pg.InfiniteLine(
            angle=90, movable=False,
            pen=pg.mkPen(color=(255, 255, 0), width=1, style=Qt.DotLine))
        self._spectrum_plot.addItem(self._marker_line)

        layout.addWidget(self._spectrum_plot, stretch=3)

        # ── Waterfall ─────────────────────────────────────────────────
        self._wf_plot = pg.PlotWidget(background="#0a0a0a")
        self._wf_plot.setMinimumHeight(120)
        self._wf_plot.setLabel("left", "Tiempo", units="s")
        self._wf_plot.setLabel("bottom", "Frecuencia", units="Hz")

        self._wf_image = pg.ImageItem()
        self._wf_plot.addItem(self._wf_image)

        # Intentar varios nombres posibles del colormap en orden de preferencia
        _cmap_candidates = [
            ("CET-L9",   "colorcet"),
            ("CET-L1",   "colorcet"),
            ("CET-CBL1", "colorcet"),
            ("inferno",   None),
            ("viridis",   None),
        ]
        wf_cmap = None
        for _name, _src in _cmap_candidates:
            try:
                wf_cmap = pg.colormap.get(_name) if _src is None else pg.colormap.get(_name, source=_src)
                if wf_cmap is not None:
                    break
            except (KeyError, Exception):
                continue
        if wf_cmap is None:
            wf_cmap = pg.colormap.get("inferno")

        self._wf_bar = pg.ColorBarItem(
            values=(-120, 0), colorMap=wf_cmap, label="dBFS")
        self._wf_bar.setImageItem(self._wf_image, insert_in=self._wf_plot.getPlotItem())

        layout.addWidget(self._wf_plot, stretch=2)

        # ── Signal power bar ─────────────────────────────────────────
        power_row = QHBoxLayout()
        power_row.addWidget(QLabel("Potencia señal:"))
        self._power_bar = pg.PlotWidget(background="#111")
        self._power_bar.setFixedHeight(30)
        self._power_bar.setYRange(0, 1)
        self._power_bar.setXRange(-120, 0)
        self._power_bar.showAxis("left", False)
        self._power_bar.getAxis("bottom").setLabel("dBFS")
        self._power_fill = pg.BarGraphItem(
            x0=[-120], x1=[-60], height=0.6, y0=[0.2],
            brush=pg.mkBrush(color=(0, 220, 100)))
        self._power_bar.addItem(self._power_fill)
        self._power_val_label = QLabel("-120 dBFS")
        self._power_val_label.setFixedWidth(90)
        self._power_val_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        power_row.addWidget(self._power_bar, stretch=1)
        power_row.addWidget(self._power_val_label)
        layout.addLayout(power_row)

    # ------------------------------------------------------------------ #
    # Data update (called from any thread via Qt signal)                  #
    # ------------------------------------------------------------------ #

    def update_spectrum(self, fft_data: np.ndarray,
                        centre_freq: float, bandwidth: float):
        """Safe to call from any thread."""
        self._fft_data = fft_data
        self._centre_freq = centre_freq
        self._bandwidth = bandwidth
        # Update peak hold
        if self._peak_enabled:
            if len(fft_data) != len(self._peak_hold):
                self._peak_hold = fft_data.copy()
            else:
                np.maximum(self._peak_hold, fft_data, out=self._peak_hold)
        self._refresh_plots()

    def update_power(self, power_db: float):
        self.signal_power_updated.emit(power_db)
        self._power_val_label.setText(f"{power_db:+.1f} dBFS")
        # Update bar
        color = (0, 220, 100) if power_db > -80 else (255, 160, 0) if power_db > -100 else (180, 40, 40)
        self._power_fill.setOpts(x0=[-120], x1=[power_db], brush=pg.mkBrush(color=color))

    # ------------------------------------------------------------------ #
    # Internal rendering                                                   #
    # ------------------------------------------------------------------ #

    def _refresh_plots(self):
        if not PYQTGRAPH_OK:
            return
        n = len(self._fft_data)
        if n == 0:
            return

        # Frequency axis
        freqs = np.linspace(
            self._centre_freq - self._bandwidth / 2,
            self._centre_freq + self._bandwidth / 2,
            n)

        # Spectrum
        self._spectrum_curve.setData(freqs, self._fft_data)
        if self._peak_enabled and len(self._peak_hold) == n:
            self._peak_curve.setData(freqs, self._peak_hold)

        # Y axis
        y_max = self._ref_level
        y_min = y_max - self._db_range
        self._spectrum_plot.setYRange(y_min, y_max, padding=0)
        self._spectrum_plot.setXRange(freqs[0], freqs[-1], padding=0)

        # Freq label
        self._freq_label.setText(f"{self._centre_freq/1e6:.4f} MHz")
        self._marker_line.setValue(self._centre_freq)

        # Waterfall
        self._waterfall_data[self._wf_line, :min(n, self._waterfall_data.shape[1])] = \
            self._fft_data[:self._waterfall_data.shape[1]]
        self._wf_line = (self._wf_line + 1) % self._waterfall_data.shape[0]

        # Roll for display
        display = np.roll(self._waterfall_data, -self._wf_line, axis=0)
        self._wf_image.setImage(display.T, autoLevels=False,
                                 levels=(y_min, y_max))
        self._wf_image.setRect(pg.QtCore.QRectF(
            freqs[0], 0, freqs[-1] - freqs[0], self._waterfall_data.shape[0]))

    # ------------------------------------------------------------------ #
    # Control handlers                                                     #
    # ------------------------------------------------------------------ #

    def _on_ref_changed(self, val: float):
        self._ref_level = val

    def _on_range_changed(self, idx: int):
        self._db_range = self._range_combo.itemData(idx)

    def _on_peak_toggled(self, checked: bool):
        self._peak_enabled = checked
        self._peak_curve.setVisible(checked)

    def _reset_peak(self):
        self._peak_hold = self._fft_data.copy()
