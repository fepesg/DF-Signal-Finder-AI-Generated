"""
Direction Finding engine.

Orchestrates a scan:
  1. Move rotor to start azimuth
  2. For each step in the range:
       a. Wait for rotor to settle
       b. Average N FFT frames of power
       c. Record (azimuth, power_dBFS)
  3. Find peak, optionally fit a parabola for sub-step accuracy
  4. Emit results and store history

The engine exposes a simple state machine:
  IDLE → SCANNING → IDLE (or IDLE → ERROR)
"""

import threading
import time
import json
import os
import csv
import logging
import datetime
from enum import Enum, auto
from typing import Optional, Callable, List, Tuple

import numpy as np
from scipy.signal import savgol_filter

logger = logging.getLogger(__name__)


class ScanState(Enum):
    IDLE     = auto()
    SCANNING = auto()
    PAUSED   = auto()
    ERROR    = auto()


class ScanResult:
    def __init__(self):
        self.timestamp: str = ""
        self.frequency_hz: float = 0.0
        self.azimuths:  List[float] = []
        self.powers_db: List[float] = []
        self.peak_az:   float = 0.0
        self.peak_db:   float = -120.0
        self.noise_db:  float = -120.0
        self.snr_db:    float = 0.0
        self.scan_duration_sec: float = 0.0
        self.valid: bool = False

    def to_dict(self) -> dict:
        return {
            "timestamp":          self.timestamp,
            "frequency_hz":       self.frequency_hz,
            "azimuths":           self.azimuths,
            "powers_db":          self.powers_db,
            "peak_az":            self.peak_az,
            "peak_db":            self.peak_db,
            "noise_db":           self.noise_db,
            "snr_db":             self.snr_db,
            "scan_duration_sec":  self.scan_duration_sec,
            "valid":              self.valid,
        }


class DFEngine:
    def __init__(self, rotor, sdr, df_config, rotor_config):
        self.rotor = rotor
        self.sdr   = sdr
        self.cfg   = df_config
        self.rcfg  = rotor_config

        self.state: ScanState = ScanState.IDLE
        self._scan_thread: Optional[threading.Thread] = None
        self._abort_event = threading.Event()

        # Scan history (list of ScanResult)
        self.history: List[ScanResult] = []

        # Callbacks
        self.on_scan_start:    Optional[Callable[[], None]]              = None
        self.on_scan_progress: Optional[Callable[[int, int, float, float], None]] = None  # step, total, az, power
        self.on_scan_complete: Optional[Callable[[ScanResult], None]]    = None
        self.on_scan_abort:    Optional[Callable[[], None]]              = None
        self.on_error:         Optional[Callable[[str], None]]           = None

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def start_scan(self,
                   min_az: Optional[float] = None,
                   max_az: Optional[float] = None,
                   step: Optional[float] = None):
        if self.state == ScanState.SCANNING:
            logger.warning("Scan ya en curso, ignorado.")
            return
        if not self.rotor.connected or not self.sdr.connected:
            self._emit_error("Rotor o SDR no conectados.")
            return

        self._abort_event.clear()
        self.state = ScanState.SCANNING

        # Allow per-call overrides of range/step
        scan_min  = min_az if min_az is not None else self.rcfg.min_az
        scan_max  = max_az if max_az is not None else self.rcfg.max_az
        scan_step = step   if step   is not None else self.rcfg.step_deg

        self._scan_thread = threading.Thread(
            target=self._scan_loop,
            args=(scan_min, scan_max, scan_step),
            daemon=True,
        )
        self._scan_thread.start()

    def abort_scan(self):
        if self.state == ScanState.SCANNING:
            self._abort_event.set()
            self.rotor.stop()

    def update_configs(self, df_config, rotor_config):
        self.cfg  = df_config
        self.rcfg = rotor_config

    # ------------------------------------------------------------------ #
    # Scan loop                                                            #
    # ------------------------------------------------------------------ #

    def _scan_loop(self, min_az: float, max_az: float, step: float):
        t_start = time.time()
        if self.on_scan_start:
            self.on_scan_start()

        # Build list of azimuths
        azimuths = list(np.arange(min_az, max_az + 0.001, step))
        total = len(azimuths)

        all_powers: List[List[float]] = []   # [scan_idx][az_idx]

        for scan_idx in range(self.cfg.num_scan_averages):
            powers_this_scan: List[float] = []

            for i, az in enumerate(azimuths):
                if self._abort_event.is_set():
                    self.state = ScanState.IDLE
                    if self.on_scan_abort:
                        self.on_scan_abort()
                    return

                # Move rotor
                self.rotor.move_to(az)

                # Wait for rotor to arrive + settle
                if not self._wait_for_rotor(az):
                    # Timeout – record whatever we have
                    logger.warning("Timeout esperando rotor en %.1f°", az)

                # Collect power measurements
                power = self._measure_power()
                powers_this_scan.append(power)

                progress_step = scan_idx * total + i + 1
                progress_total = total * self.cfg.num_scan_averages
                if self.on_scan_progress:
                    self.on_scan_progress(progress_step, progress_total, az, power)

                logger.debug("Az=%.1f°  P=%.1f dBFS", az, power)

            all_powers.append(powers_this_scan)

        # Average across scans
        avg_powers = np.mean(all_powers, axis=0).tolist()

        # Build result
        result = self._build_result(azimuths, avg_powers,
                                    time.time() - t_start)
        self._save_result(result)
        self.history.append(result)
        if len(self.history) > 50:
            self.history = self.history[-50:]

        self.state = ScanState.IDLE
        if self.on_scan_complete:
            self.on_scan_complete(result)

    def _wait_for_rotor(self, target_az: float, timeout: float = 60.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._abort_event.is_set():
                return False
            if abs(self.rotor.azimuth - target_az) <= 2.0:
                # Extra settle time
                time.sleep(self.rcfg.settle_sec)
                return True
            time.sleep(0.1)
        return False

    def _measure_power(self) -> float:
        """Average N frames of signal power."""
        n = max(1, self.cfg.power_avg_frames if hasattr(self.cfg, 'power_avg_frames')
                   else 10)
        # Tell simulated SDR the current azimuth (no-op on real SDR)
        if hasattr(self.sdr, 'set_current_azimuth'):
            self.sdr.set_current_azimuth(self.rotor.azimuth)

        samples = []
        for _ in range(n):
            if self._abort_event.is_set():
                break
            samples.append(self.sdr.measure_power_db())
            time.sleep(max(0.02, self.rcfg.dwell_sec / n))

        return float(np.mean(samples)) if samples else -120.0

    def _build_result(self, azimuths: List[float], powers: List[float],
                      duration: float) -> ScanResult:
        r = ScanResult()
        r.timestamp = datetime.datetime.now().isoformat(timespec="seconds")
        r.frequency_hz = self.sdr.centre_freq
        r.azimuths  = azimuths
        r.powers_db = powers
        r.scan_duration_sec = duration

        if not powers:
            r.valid = False
            return r

        arr = np.array(powers)
        # Smooth with Savitzky-Golay (gentle)
        if len(arr) >= 5:
            try:
                arr_smooth = savgol_filter(arr, min(5, len(arr) if len(arr) % 2 == 1
                                                      else len(arr) - 1), 2)
            except Exception:
                arr_smooth = arr
        else:
            arr_smooth = arr

        peak_idx = int(np.argmax(arr_smooth))
        r.peak_az  = azimuths[peak_idx]
        r.peak_db  = float(arr[peak_idx])

        # Parabolic interpolation for sub-step accuracy
        if 0 < peak_idx < len(arr_smooth) - 1:
            alpha = arr_smooth[peak_idx - 1]
            beta  = arr_smooth[peak_idx]
            gamma = arr_smooth[peak_idx + 1]
            denom = 2 * (2 * beta - alpha - gamma)
            if abs(denom) > 1e-6:
                offset = (alpha - gamma) / denom   # in steps
                step   = azimuths[1] - azimuths[0] if len(azimuths) > 1 else 1.0
                r.peak_az = azimuths[peak_idx] + offset * step

        # Noise floor: median of the lower 50% of readings
        sorted_p = np.sort(arr)
        r.noise_db = float(np.median(sorted_p[:max(1, len(sorted_p) // 2)]))
        r.snr_db   = r.peak_db - r.noise_db
        r.valid    = r.snr_db >= self.cfg.peak_threshold_db

        return r

    def _save_result(self, result: ScanResult):
        if not self.cfg.save_scan_results:
            return
        os.makedirs(self.cfg.results_dir, exist_ok=True)
        safe_ts = result.timestamp.replace(":", "-")

        # JSON
        json_path = os.path.join(self.cfg.results_dir, f"scan_{safe_ts}.json")
        try:
            with open(json_path, "w") as f:
                json.dump(result.to_dict(), f, indent=2)
        except Exception as e:
            logger.warning("No se pudo guardar JSON: %s", e)

        # CSV
        if self.cfg.export_csv:
            csv_path = os.path.join(self.cfg.results_dir, f"scan_{safe_ts}.csv")
            try:
                with open(csv_path, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["azimuth_deg", "power_dbfs"])
                    for az, pw in zip(result.azimuths, result.powers_db):
                        writer.writerow([az, pw])
            except Exception as e:
                logger.warning("No se pudo guardar CSV: %s", e)

    def _emit_error(self, msg: str):
        logger.error(msg)
        self.state = ScanState.ERROR
        if self.on_error:
            self.on_error(msg)
