"""
Configuration dialog – SDR, Rotor, DF settings.
"""

from PyQt5.QtWidgets import (
    QDialog, QDialogButtonBox, QTabWidget, QWidget,
    QFormLayout, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox,
    QCheckBox, QPushButton, QGroupBox, QMessageBox
)
from PyQt5.QtCore import Qt

try:
    import serial.tools.list_ports as list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False


class ConfigDialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.cfg = config
        self.setWindowTitle("Configuración")
        self.setMinimumWidth(480)
        self._setup_ui()
        self._load()

    # ------------------------------------------------------------------ #
    # UI                                                                   #
    # ------------------------------------------------------------------ #

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        self._tabs.addTab(self._rotor_tab(), "🔄 Rotor")
        self._tabs.addTab(self._sdr_tab(),   "📡 SDR / SDRconnect")
        self._tabs.addTab(self._df_tab(),    "📍 DF / Escaneo")
        self._tabs.addTab(self._ui_tab(),    "🖥  Interfaz")

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self._apply)
        layout.addWidget(buttons)

    # ── Rotor tab ─────────────────────────────────────────────────────

    def _rotor_tab(self) -> QWidget:
        w = QWidget()
        fl = QFormLayout(w)
        fl.setRowWrapPolicy(QFormLayout.WrapLongRows)

        # COM port
        port_row = QHBoxLayout()
        self._port_edit = QLineEdit()
        port_row.addWidget(self._port_edit)
        self._scan_ports_btn = QPushButton("Escanear")
        self._scan_ports_btn.setFixedWidth(80)
        self._scan_ports_btn.clicked.connect(self._scan_ports)
        port_row.addWidget(self._scan_ports_btn)
        self._port_combo = QComboBox()
        self._port_combo.setFixedWidth(120)
        self._port_combo.currentTextChanged.connect(self._port_edit.setText)
        port_row.addWidget(self._port_combo)
        fl.addRow("Puerto COM:", port_row)

        self._baud_combo = QComboBox()
        for b in [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]:
            self._baud_combo.addItem(str(b), b)
        fl.addRow("Velocidad (baud):", self._baud_combo)

        self._min_az_spin = QDoubleSpinBox()
        self._min_az_spin.setRange(0, 359)
        self._min_az_spin.setSuffix("°")
        fl.addRow("Azimut mínimo:", self._min_az_spin)

        self._max_az_spin = QDoubleSpinBox()
        self._max_az_spin.setRange(1, 360)
        self._max_az_spin.setSuffix("°")
        fl.addRow("Azimut máximo:", self._max_az_spin)

        self._step_spin = QDoubleSpinBox()
        self._step_spin.setRange(0.5, 45)
        self._step_spin.setSingleStep(0.5)
        self._step_spin.setSuffix("°")
        fl.addRow("Paso de escaneo:", self._step_spin)

        self._dwell_spin = QDoubleSpinBox()
        self._dwell_spin.setRange(0.1, 30)
        self._dwell_spin.setSingleStep(0.1)
        self._dwell_spin.setSuffix(" s")
        fl.addRow("Tiempo en posición:", self._dwell_spin)

        self._settle_spin = QDoubleSpinBox()
        self._settle_spin.setRange(0.0, 10)
        self._settle_spin.setSingleStep(0.1)
        self._settle_spin.setSuffix(" s")
        fl.addRow("Tiempo asentamiento:", self._settle_spin)

        self._offset_spin = QDoubleSpinBox()
        self._offset_spin.setRange(-180, 180)
        self._offset_spin.setSuffix("°")
        fl.addRow("Offset antena:", self._offset_spin)

        self._timeout_spin = QDoubleSpinBox()
        self._timeout_spin.setRange(0.5, 30)
        self._timeout_spin.setSuffix(" s")
        fl.addRow("Timeout conexión:", self._timeout_spin)

        return w

    # ── SDR tab ───────────────────────────────────────────────────────

    def _sdr_tab(self) -> QWidget:
        w = QWidget()
        fl = QFormLayout(w)

        self._sdr_url_edit = QLineEdit()
        self._sdr_url_edit.setPlaceholderText("http://localhost:9901")
        fl.addRow("URL SDRconnect:", self._sdr_url_edit)

        self._sdr_ws_edit = QLineEdit()
        self._sdr_ws_edit.setPlaceholderText("ws://localhost:9901/api/v1/spectrum")
        fl.addRow("WebSocket URL:", self._sdr_ws_edit)

        self._freq_spin = QDoubleSpinBox()
        self._freq_spin.setRange(0.001, 6000)
        self._freq_spin.setDecimals(6)
        self._freq_spin.setSuffix(" MHz")
        fl.addRow("Frecuencia central:", self._freq_spin)

        self._bw_spin = QDoubleSpinBox()
        self._bw_spin.setRange(1, 20000)
        self._bw_spin.setSuffix(" kHz")
        fl.addRow("Ancho de banda:", self._bw_spin)

        self._gain_spin = QDoubleSpinBox()
        self._gain_spin.setRange(0, 80)
        self._gain_spin.setSuffix(" dB")
        fl.addRow("Ganancia:", self._gain_spin)

        self._squelch_spin = QDoubleSpinBox()
        self._squelch_spin.setRange(-130, 0)
        self._squelch_spin.setSuffix(" dBFS")
        fl.addRow("Squelch:", self._squelch_spin)

        self._fft_size_combo = QComboBox()
        for s in [256, 512, 1024, 2048, 4096, 8192]:
            self._fft_size_combo.addItem(str(s), s)
        fl.addRow("Tamaño FFT:", self._fft_size_combo)

        self._avg_frames_spin = QSpinBox()
        self._avg_frames_spin.setRange(1, 200)
        fl.addRow("Frames promedio (DF):", self._avg_frames_spin)

        self._ibw_spin = QDoubleSpinBox()
        self._ibw_spin.setRange(0, 20000)
        self._ibw_spin.setSuffix(" kHz  (0=todo el span)")
        fl.addRow("BW integración potencia:", self._ibw_spin)

        return w

    # ── DF tab ────────────────────────────────────────────────────────

    def _df_tab(self) -> QWidget:
        w = QWidget()
        fl = QFormLayout(w)

        self._num_avg_spin = QSpinBox()
        self._num_avg_spin.setRange(1, 10)
        fl.addRow("Escaneos a promediar:", self._num_avg_spin)

        self._peak_thresh_spin = QDoubleSpinBox()
        self._peak_thresh_spin.setRange(0, 30)
        self._peak_thresh_spin.setSuffix(" dB sobre ruido")
        fl.addRow("Umbral pico válido:", self._peak_thresh_spin)

        self._save_results_cb = QCheckBox("Guardar resultados en disco")
        fl.addRow("", self._save_results_cb)

        self._export_csv_cb = QCheckBox("Exportar también CSV")
        fl.addRow("", self._export_csv_cb)

        self._results_dir_edit = QLineEdit()
        fl.addRow("Directorio resultados:", self._results_dir_edit)

        return w

    # ── UI tab ────────────────────────────────────────────────────────

    def _ui_tab(self) -> QWidget:
        w = QWidget()
        fl = QFormLayout(w)

        self._spectrum_ms_spin = QSpinBox()
        self._spectrum_ms_spin.setRange(20, 500)
        self._spectrum_ms_spin.setSuffix(" ms")
        fl.addRow("Intervalo actualización espectro:", self._spectrum_ms_spin)

        self._wf_lines_spin = QSpinBox()
        self._wf_lines_spin.setRange(50, 1000)
        fl.addRow("Líneas waterfall:", self._wf_lines_spin)

        self._hist_count_spin = QSpinBox()
        self._hist_count_spin.setRange(0, 20)
        fl.addRow("Escaneos históricos polar:", self._hist_count_spin)

        self._log_level_combo = QComboBox()
        for lv in ["DEBUG", "INFO", "WARNING", "ERROR"]:
            self._log_level_combo.addItem(lv)
        fl.addRow("Nivel de log:", self._log_level_combo)

        return w

    # ------------------------------------------------------------------ #
    # Load / Save                                                          #
    # ------------------------------------------------------------------ #

    def _load(self):
        r = self.cfg.rotor
        self._port_edit.setText(r.port)
        idx = self._baud_combo.findData(r.baud)
        if idx >= 0:
            self._baud_combo.setCurrentIndex(idx)
        self._min_az_spin.setValue(r.min_az)
        self._max_az_spin.setValue(r.max_az)
        self._step_spin.setValue(r.step_deg)
        self._dwell_spin.setValue(r.dwell_sec)
        self._settle_spin.setValue(r.settle_sec)
        self._offset_spin.setValue(r.antenna_offset)
        self._timeout_spin.setValue(r.connection_timeout)

        s = self.cfg.sdr
        self._sdr_url_edit.setText(s.base_url)
        self._sdr_ws_edit.setText(s.ws_url)
        self._freq_spin.setValue(s.frequency_hz / 1e6)
        self._bw_spin.setValue(s.bandwidth_hz / 1e3)
        self._gain_spin.setValue(s.gain_db)
        self._squelch_spin.setValue(s.squelch_db)
        idx = self._fft_size_combo.findData(s.fft_size)
        if idx >= 0:
            self._fft_size_combo.setCurrentIndex(idx)
        self._avg_frames_spin.setValue(s.power_avg_frames)
        self._ibw_spin.setValue(s.power_integration_bw / 1e3)

        d = self.cfg.df
        self._num_avg_spin.setValue(d.num_scan_averages)
        self._peak_thresh_spin.setValue(d.peak_threshold_db)
        self._save_results_cb.setChecked(d.save_scan_results)
        self._export_csv_cb.setChecked(d.export_csv)
        self._results_dir_edit.setText(d.results_dir)

        self._spectrum_ms_spin.setValue(self.cfg.spectrum_update_ms)
        self._wf_lines_spin.setValue(self.cfg.waterfall_lines)
        self._hist_count_spin.setValue(self.cfg.polar_history_count)
        idx = self._log_level_combo.findText(self.cfg.log_level)
        if idx >= 0:
            self._log_level_combo.setCurrentIndex(idx)

    def _apply(self):
        r = self.cfg.rotor
        r.port              = self._port_edit.text().strip()
        r.baud              = self._baud_combo.currentData()
        r.min_az            = self._min_az_spin.value()
        r.max_az            = self._max_az_spin.value()
        r.step_deg          = self._step_spin.value()
        r.dwell_sec         = self._dwell_spin.value()
        r.settle_sec        = self._settle_spin.value()
        r.antenna_offset    = self._offset_spin.value()
        r.connection_timeout = self._timeout_spin.value()

        s = self.cfg.sdr
        s.base_url              = self._sdr_url_edit.text().strip()
        s.ws_url                = self._sdr_ws_edit.text().strip()
        s.frequency_hz          = self._freq_spin.value() * 1e6
        s.bandwidth_hz          = self._bw_spin.value() * 1e3
        s.gain_db               = self._gain_spin.value()
        s.squelch_db            = self._squelch_spin.value()
        s.fft_size              = self._fft_size_combo.currentData()
        s.power_avg_frames      = self._avg_frames_spin.value()
        s.power_integration_bw  = self._ibw_spin.value() * 1e3

        d = self.cfg.df
        d.num_scan_averages  = self._num_avg_spin.value()
        d.peak_threshold_db  = self._peak_thresh_spin.value()
        d.save_scan_results  = self._save_results_cb.isChecked()
        d.export_csv         = self._export_csv_cb.isChecked()
        d.results_dir        = self._results_dir_edit.text().strip()

        self.cfg.spectrum_update_ms  = self._spectrum_ms_spin.value()
        self.cfg.waterfall_lines     = self._wf_lines_spin.value()
        self.cfg.polar_history_count = self._hist_count_spin.value()
        self.cfg.log_level           = self._log_level_combo.currentText()

        self.cfg.save()

    def _accept(self):
        self._apply()
        self.accept()

    def _scan_ports(self):
        self._port_combo.clear()
        if SERIAL_AVAILABLE:
            ports = list_ports.comports()
            for p in ports:
                self._port_combo.addItem(p.device)
            if not ports:
                self._port_combo.addItem("(sin puertos)")
        else:
            QMessageBox.warning(self, "pyserial", "pyserial no instalado.")
