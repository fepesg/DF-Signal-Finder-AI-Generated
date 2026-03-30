"""
Polar DF Plot Widget.

Shows azimuth (0–360) vs signal power in a radar-style polar chart.
  - Current scan (bright)
  - Historical scans (faded)
  - North/cardinal markers
  - Peak marker with bearing label
  - Configurable range arc overlay
"""

import math
import numpy as np
from typing import List, Optional, Tuple

from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
from PyQt5.QtCore import Qt, QRectF, QPointF, pyqtSignal
from PyQt5.QtGui import (QPainter, QPen, QBrush, QColor, QFont,
                          QPolygonF, QPainterPath, QLinearGradient)

try:
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.figure import Figure
    import matplotlib.pyplot as plt
    MATPLOTLIB_OK = True
except ImportError:
    MATPLOTLIB_OK = False


class PolarDFWidget(QWidget):
    """Polar chart showing signal strength vs azimuth."""

    bearing_selected = pyqtSignal(float)   # emitted when user clicks a bearing

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scans: List[Tuple[List[float], List[float]]] = []  # (azimuths, powers)
        self._current: Optional[Tuple[List[float], List[float]]] = None
        self._peak_az: float = 0.0
        self._peak_db: float = -120.0
        self._min_az: float = 0.0
        self._max_az: float = 360.0
        self._max_history: int = 5
        self._rotor_az: float = 0.0   # live rotor azimuth

        self._setup_ui()

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def set_scan_result(self, azimuths: List[float], powers: List[float],
                        peak_az: float, peak_db: float):
        if self._current is not None:
            self._scans.append(self._current)
            if len(self._scans) > self._max_history:
                self._scans = self._scans[-self._max_history:]
        self._current = (azimuths, powers)
        self._peak_az = peak_az
        self._peak_db = peak_db
        self._refresh()

    def set_rotor_azimuth(self, az: float):
        self._rotor_az = az
        self.update()

    def set_scan_range(self, min_az: float, max_az: float):
        self._min_az = min_az
        self._max_az = max_az
        self.update()

    def set_history_count(self, n: int):
        self._max_history = max(0, n)

    def clear(self):
        self._scans.clear()
        self._current = None
        self._refresh()

    # ------------------------------------------------------------------ #
    # UI                                                                   #
    # ------------------------------------------------------------------ #

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)

        if MATPLOTLIB_OK:
            self._fig = Figure(facecolor="#0a0a0a", figsize=(5, 5))
            self._ax = self._fig.add_subplot(111, polar=True,
                                              facecolor="#0d0d0d")
            self._canvas = FigureCanvas(self._fig)
            self._canvas.setMinimumSize(250, 250)
            layout.addWidget(self._canvas)
        else:
            # Fallback: QPainter-based polar plot
            self._canvas = _QtPolarCanvas(self)
            layout.addWidget(self._canvas)

        # Bottom info row
        info = QHBoxLayout()
        self._peak_label = QLabel("Pico: –")
        self._peak_label.setStyleSheet("color:#ffaa00; font-weight:bold;")
        info.addWidget(self._peak_label)
        info.addStretch()
        btn_clear = QPushButton("Limpiar")
        btn_clear.setFixedWidth(70)
        btn_clear.clicked.connect(self.clear)
        info.addWidget(btn_clear)
        layout.addLayout(info)

    def _refresh(self):
        if MATPLOTLIB_OK:
            self._render_matplotlib()
        else:
            self._canvas.set_data(self._scans, self._current,
                                   self._peak_az, self._rotor_az,
                                   self._min_az, self._max_az)
            self._canvas.update()

        if self._current:
            az_str = f"{self._peak_az:.1f}°" if self._peak_az >= 0 else "–"
            self._peak_label.setText(
                f"Pico: {az_str}  ({self._peak_db:+.1f} dBFS)")

    def _render_matplotlib(self):
        ax = self._ax
        ax.cla()
        ax.set_facecolor("#0d0d0d")
        ax.tick_params(colors="#888888", labelsize=8)
        ax.spines["polar"].set_color("#333333")
        ax.set_theta_zero_location("N")   # 0° = North (top)
        ax.set_theta_direction(-1)         # clockwise (compass convention)
        ax.set_rlabel_position(135)
        ax.grid(color="#2a2a2a", linewidth=0.8)

        # Scan-range arc
        if abs(self._max_az - self._min_az) < 360:
            az_rad = [math.radians(a)
                      for a in np.linspace(self._min_az, self._max_az, 200)]
            r_arc = [1.05] * len(az_rad)
            ax.plot(az_rad, r_arc, color="#334455", linewidth=4, solid_capstyle="round")

        # Determine dB range
        all_powers: List[float] = []
        for az, pw in (self._scans + ([self._current] if self._current else [])):
            all_powers.extend(pw)
        if not all_powers:
            self._canvas.draw()
            return

        db_min = min(all_powers) - 5
        db_max = max(all_powers) + 5
        db_range = db_max - db_min if db_max > db_min else 10

        def normalize(powers):
            return [(p - db_min) / db_range for p in powers]

        # Historical scans (faded)
        for idx, (azs, pws) in enumerate(self._scans):
            alpha = 0.15 + 0.25 * (idx + 1) / max(1, len(self._scans))
            rads = [math.radians(a) for a in azs]
            norms = normalize(pws)
            ax.plot(rads, norms, color="#4488ff", alpha=alpha, linewidth=1)
            ax.fill(rads, norms, color="#2244aa", alpha=alpha * 0.4)

        # Current scan (bright)
        if self._current:
            azs, pws = self._current
            rads = [math.radians(a) for a in azs]
            norms = normalize(pws)
            ax.plot(rads, norms, color="#00ccff", linewidth=2, zorder=5)
            ax.fill(rads, norms, color="#004488", alpha=0.5, zorder=4)

            # Peak marker
            if self._peak_db > db_min:
                prad = math.radians(self._peak_az)
                pnorm = (self._peak_db - db_min) / db_range
                ax.plot([prad], [pnorm], "o", color="#ffaa00",
                         markersize=10, zorder=10)
                ax.annotate(f"{self._peak_az:.1f}°",
                             xy=(prad, pnorm),
                             xytext=(prad + 0.1, pnorm + 0.05),
                             color="#ffaa00", fontsize=8, fontweight="bold",
                             zorder=11)

        # Rotor position line
        rrad = math.radians(self._rotor_az)
        ax.plot([rrad, rrad], [0, 1.05], color="#ff4444",
                 linewidth=1.5, linestyle="--", alpha=0.8, zorder=8)

        # Axis labels (dB values)
        r_ticks = np.linspace(0, 1, 5)
        ax.set_rticks(r_ticks)
        ax.set_yticklabels(
            [f"{db_min + v * db_range:.0f}" for v in r_ticks],
            color="#666666", size=7)
        ax.set_rlim(0, 1.1)

        self._fig.tight_layout(pad=0.5)
        self._canvas.draw()


# ─── Qt native polar canvas (fallback) ──────────────────────────────────────

class _QtPolarCanvas(QWidget):
    """
    Simple Qt-painter polar chart.
    Used when matplotlib is not available.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scans = []
        self._current = None
        self._peak_az = 0.0
        self._rotor_az = 0.0
        self._min_az = 0.0
        self._max_az = 360.0
        self.setMinimumSize(250, 250)

    def set_data(self, scans, current, peak_az, rotor_az, min_az, max_az):
        self._scans = scans
        self._current = current
        self._peak_az = peak_az
        self._rotor_az = rotor_az
        self._min_az = min_az
        self._max_az = max_az

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        radius = min(cx, cy) - 20

        # Background
        p.fillRect(0, 0, w, h, QColor("#0a0a0a"))

        # Grid circles
        p.setPen(QPen(QColor("#222222"), 1))
        for i in range(1, 5):
            r = int(radius * i / 4)
            p.drawEllipse(int(cx - r), int(cy - r), r * 2, r * 2)

        # Cardinal lines and labels
        cardinals = [(0, "N"), (90, "E"), (180, "S"), (270, "O")]
        p.setPen(QPen(QColor("#444444"), 1))
        font = QFont("Consolas", 8)
        p.setFont(font)
        p.setPen(QColor("#888888"))
        for deg, label in cardinals:
            rad = math.radians(deg - 90)
            x = cx + (radius + 12) * math.cos(rad)
            y = cy + (radius + 12) * math.sin(rad)
            p.drawText(int(x - 8), int(y + 4), label)

        if not self._current:
            p.end()
            return

        azs, pws = self._current
        if not azs:
            p.end()
            return

        db_min = min(pws) - 2
        db_max = max(pws) + 2
        db_range = max(db_max - db_min, 1)

        def to_xy(az_deg, power_db):
            r = radius * (power_db - db_min) / db_range
            rad = math.radians(az_deg - 90)
            return cx + r * math.cos(rad), cy + r * math.sin(rad)

        # Draw polygon
        poly = QPolygonF()
        for az, pw in zip(azs, pws):
            x, y = to_xy(az, pw)
            poly.append(QPointF(x, y))

        path = QPainterPath()
        if len(poly):
            path.moveTo(poly[0])
            for pt in poly:
                path.lineTo(pt)
            path.closeSubpath()

        p.setBrush(QBrush(QColor(0, 68, 136, 100)))
        p.setPen(QPen(QColor("#00ccff"), 2))
        p.drawPath(path)

        # Peak marker
        px, py = to_xy(self._peak_az, max(pws))
        p.setPen(QPen(QColor("#ffaa00"), 2))
        p.setBrush(QBrush(QColor("#ffaa00")))
        p.drawEllipse(int(px - 5), int(py - 5), 10, 10)

        # Rotor line
        rad = math.radians(self._rotor_az - 90)
        p.setPen(QPen(QColor("#ff4444"), 1, Qt.DashLine))
        p.drawLine(int(cx), int(cy),
                   int(cx + radius * math.cos(rad)),
                   int(cy + radius * math.sin(rad)))

        p.end()
