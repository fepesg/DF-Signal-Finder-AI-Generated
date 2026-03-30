"""
SDRconnect API client.

SDRconnect (by Airspy) exposes a REST+WebSocket API typically on port 9901.

REST endpoints (base: http://localhost:9901/api/v1):
  GET  /radio/start              – Start reception
  GET  /radio/stop               – Stop reception
  GET  /radio/frequency          – Get centre frequency (Hz)
  POST /radio/frequency          – Set centre frequency  {"value": <Hz>}
  GET  /radio/gain               – Get gain
  POST /radio/gain               – Set gain              {"value": <dB>}
  GET  /radio/samplerate         – Get sample rate
  POST /radio/samplerate         – {"value": <Hz>}
  GET  /radio/squelch            – Get squelch level
  POST /radio/squelch            – {"value": <dBFS>}
  GET  /spectrum                 – Snapshot of current FFT (JSON)

WebSocket (ws://localhost:9901/api/v1/spectrum):
  Server pushes JSON frames:
    {"fft": [<dBFS>, ...], "centre_freq": <Hz>, "bandwidth": <Hz>}

If SDRconnect uses a different API layout you can adjust the path
constants at the top of this file.
"""

import threading
import time
import json
import logging
import queue
from typing import Optional, Callable, List

import numpy as np

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

try:
    import websocket   # websocket-client package
    WS_AVAILABLE = True
except ImportError:
    WS_AVAILABLE = False

logger = logging.getLogger(__name__)

# ── API paths (adjust to match your SDRconnect version) ──────────────────────
API_START       = "/api/v1/radio/start"
API_STOP        = "/api/v1/radio/stop"
API_FREQUENCY   = "/api/v1/radio/frequency"
API_GAIN        = "/api/v1/radio/gain"
API_SAMPLERATE  = "/api/v1/radio/samplerate"
API_SQUELCH     = "/api/v1/radio/squelch"
API_SPECTRUM    = "/api/v1/spectrum"
API_WS_SPECTRUM = "/api/v1/spectrum"   # WebSocket path


class SDRClient:
    RECONNECT_DELAY = 3.0   # seconds between WS reconnect attempts
    HTTP_TIMEOUT    = 2.0

    def __init__(self, config):
        self.cfg = config
        self._connected = False
        self._running = False

        # Latest spectrum data
        self._fft_data: np.ndarray = np.full(config.fft_size, -120.0)
        self._centre_freq: float = config.frequency_hz
        self._bandwidth: float = config.bandwidth_hz
        self._signal_power: float = -120.0   # dBFS – integrated over integration BW

        self._stop_event = threading.Event()
        self._ws_thread: Optional[threading.Thread] = None
        self._ws: Optional["websocket.WebSocketApp"] = None

        # Callbacks
        self.on_spectrum:       Optional[Callable[[np.ndarray, float, float], None]] = None
        self.on_signal_power:   Optional[Callable[[float], None]] = None
        self.on_status:         Optional[Callable[[str], None]]   = None
        self.on_error:          Optional[Callable[[str], None]]   = None

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def connect(self) -> bool:
        if not REQUESTS_AVAILABLE:
            self._emit_error("requests no instalado. Ejecuta: pip install requests")
            return False
        # Verify REST reachability
        try:
            r = requests.get(self._url(API_FREQUENCY), timeout=self.HTTP_TIMEOUT)
            r.raise_for_status()
            self._connected = True
            logger.info("SDRconnect accesible en %s", self.cfg.base_url)
        except Exception as e:
            self._emit_error(f"SDRconnect no accesible: {e}")
            return False

        # Start WebSocket listener
        self._stop_event.clear()
        self._start_ws()
        self._emit_status("SDR conectado")
        return True

    def disconnect(self):
        self._stop_event.set()
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
        if self._ws_thread:
            self._ws_thread.join(timeout=3.0)
        self._connected = False
        self._emit_status("SDR desconectado")

    @property
    def connected(self) -> bool:
        return self._connected

    def start_radio(self):
        self._get(API_START)
        self._running = True

    def stop_radio(self):
        self._get(API_STOP)
        self._running = False

    def set_frequency(self, hz: float):
        self._post(API_FREQUENCY, {"value": hz})
        self._centre_freq = hz

    def get_frequency(self) -> Optional[float]:
        data = self._get_json(API_FREQUENCY)
        if data:
            return data.get("value")
        return None

    def set_gain(self, db: float):
        self._post(API_GAIN, {"value": db})

    def set_squelch(self, dbfs: float):
        self._post(API_SQUELCH, {"value": dbfs})

    def get_spectrum_snapshot(self) -> Optional[np.ndarray]:
        """HTTP-based snapshot (fallback when WS not available)."""
        data = self._get_json(API_SPECTRUM)
        if data and "fft" in data:
            return np.array(data["fft"], dtype=np.float32)
        return None

    @property
    def fft_data(self) -> np.ndarray:
        return self._fft_data.copy()

    @property
    def signal_power(self) -> float:
        return self._signal_power

    @property
    def centre_freq(self) -> float:
        return self._centre_freq

    @property
    def bandwidth(self) -> float:
        return self._bandwidth

    def measure_power_db(self) -> float:
        """
        Integrate FFT power over the configured integration bandwidth.
        Returns power in dBFS.
        """
        fft = self._fft_data
        if self.cfg.power_integration_bw > 0 and self._bandwidth > 0:
            bw = self._bandwidth
            ibw = self.cfg.power_integration_bw
            n = len(fft)
            centre_bin = n // 2
            half_bins = int(n * (ibw / bw) / 2)
            lo = max(0, centre_bin - half_bins)
            hi = min(n - 1, centre_bin + half_bins)
            sub = fft[lo:hi + 1]
        else:
            sub = fft
        # Power sum in linear, back to dB
        linear = 10 ** (sub / 10.0)
        total = np.sum(linear)
        if total <= 0:
            return -120.0
        return 10 * np.log10(total)

    # ------------------------------------------------------------------ #
    # WebSocket                                                            #
    # ------------------------------------------------------------------ #

    def _start_ws(self):
        if not WS_AVAILABLE:
            logger.warning("websocket-client no disponible, usando polling HTTP")
            self._ws_thread = threading.Thread(target=self._http_poll_loop, daemon=True)
            self._ws_thread.start()
            return

        ws_url = self.cfg.ws_url
        logger.info("Conectando WS a %s", ws_url)

        self._ws_thread = threading.Thread(
            target=self._ws_loop, args=(ws_url,), daemon=True
        )
        self._ws_thread.start()

    def _ws_loop(self, url: str):
        while not self._stop_event.is_set():
            try:
                self._ws = websocket.WebSocketApp(
                    url,
                    on_message=self._on_ws_message,
                    on_error=self._on_ws_error,
                    on_close=self._on_ws_close,
                    on_open=self._on_ws_open,
                )
                self._ws.run_forever(ping_interval=10, ping_timeout=5)
            except Exception as e:
                logger.error("WS error: %s", e)
            if not self._stop_event.is_set():
                logger.info("WS reconectando en %.1fs...", self.RECONNECT_DELAY)
                time.sleep(self.RECONNECT_DELAY)

    def _on_ws_open(self, ws):
        logger.info("WebSocket abierto")
        self._emit_status("WS conectado")

    def _on_ws_message(self, ws, message):
        try:
            data = json.loads(message)
            self._process_spectrum_frame(data)
        except Exception as e:
            logger.debug("WS mensaje inválido: %s", e)

    def _on_ws_error(self, ws, error):
        logger.warning("WS error: %s", error)

    def _on_ws_close(self, ws, code, reason):
        logger.info("WS cerrado: %s %s", code, reason)

    def _process_spectrum_frame(self, data: dict):
        if "fft" not in data:
            return
        fft = np.array(data["fft"], dtype=np.float32)
        if len(fft) == 0:
            return
        self._fft_data = fft
        if "centre_freq" in data:
            self._centre_freq = float(data["centre_freq"])
        if "bandwidth" in data:
            self._bandwidth = float(data["bandwidth"])
        self._signal_power = self.measure_power_db()
        if self.on_spectrum:
            self.on_spectrum(fft, self._centre_freq, self._bandwidth)
        if self.on_signal_power:
            self.on_signal_power(self._signal_power)

    # ------------------------------------------------------------------ #
    # HTTP polling fallback                                                #
    # ------------------------------------------------------------------ #

    def _http_poll_loop(self):
        interval = max(0.05, self.cfg.fft_size / self.cfg.sample_rate)
        while not self._stop_event.is_set():
            data = self._get_json(API_SPECTRUM)
            if data:
                self._process_spectrum_frame(data)
            time.sleep(interval)

    # ------------------------------------------------------------------ #
    # HTTP helpers                                                         #
    # ------------------------------------------------------------------ #

    def _url(self, path: str) -> str:
        return self.cfg.base_url.rstrip("/") + path

    def _get(self, path: str):
        try:
            requests.get(self._url(path), timeout=self.HTTP_TIMEOUT)
        except Exception as e:
            logger.warning("GET %s failed: %s", path, e)

    def _get_json(self, path: str) -> Optional[dict]:
        try:
            r = requests.get(self._url(path), timeout=self.HTTP_TIMEOUT)
            r.raise_for_status()
            return r.json()
        except Exception:
            return None

    def _post(self, path: str, payload: dict):
        try:
            requests.post(self._url(path), json=payload, timeout=self.HTTP_TIMEOUT)
        except Exception as e:
            logger.warning("POST %s failed: %s", path, e)

    def _emit_status(self, msg: str):
        if self.on_status:
            self.on_status(msg)

    def _emit_error(self, msg: str):
        logger.error(msg)
        if self.on_error:
            self.on_error(msg)


# ─── Simulated SDR client ────────────────────────────────────────────────────

class SimulatedSDR:
    """Generates synthetic spectrum data for testing without hardware."""

    def __init__(self, config):
        self.cfg = config
        self._connected = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._fft_size = config.fft_size
        self._centre_freq = config.frequency_hz
        self._bandwidth = config.bandwidth_hz or 2_400_000.0

        # Fake signal at a fixed azimuth
        self._signal_az = 135.0    # degrees (ground truth for simulation)
        self._current_az = 0.0    # updated by DF engine

        self._fft_data = np.full(self._fft_size, -110.0, dtype=np.float32)
        self._signal_power = -110.0

        self.on_spectrum:     Optional[Callable] = None
        self.on_signal_power: Optional[Callable] = None
        self.on_status:       Optional[Callable] = None
        self.on_error:        Optional[Callable] = None

    def connect(self) -> bool:
        self._connected = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if self.on_status:
            self.on_status("SDR simulado – conectado")
        return True

    def disconnect(self):
        self._stop_event.set()
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def start_radio(self): pass
    def stop_radio(self): pass

    def set_frequency(self, hz: float):
        self._centre_freq = hz

    def get_frequency(self) -> float:
        return self._centre_freq

    def set_gain(self, db: float): pass
    def set_squelch(self, db: float): pass

    @property
    def fft_data(self) -> np.ndarray:
        return self._fft_data.copy()

    @property
    def signal_power(self) -> float:
        return self._signal_power

    @property
    def centre_freq(self) -> float:
        return self._centre_freq

    @property
    def bandwidth(self) -> float:
        return self._bandwidth

    def measure_power_db(self) -> float:
        return self._signal_power

    def set_current_azimuth(self, az: float):
        self._current_az = az

    def _run(self):
        rng = np.random.default_rng()
        t = 0.0
        while not self._stop_event.is_set():
            n = self._fft_size
            # Noise floor
            noise = rng.normal(-110, 3, n).astype(np.float32)
            # Add a fake signal peak in the spectrum (narrowband)
            peak_bin = n // 2 + rng.integers(-5, 5)
            noise[max(0, peak_bin - 2):min(n, peak_bin + 3)] += self._signal_strength()
            self._fft_data = noise
            # Integrated power
            linear = 10 ** (noise / 10.0)
            total = np.sum(linear)
            self._signal_power = 10 * np.log10(max(total, 1e-20))
            if self.on_spectrum:
                self.on_spectrum(noise, self._centre_freq, self._bandwidth)
            if self.on_signal_power:
                self.on_signal_power(self._signal_power)
            t += 0.05
            time.sleep(0.05)

    def _signal_strength(self) -> float:
        """Returns signal amplitude as function of angular distance from simulated source."""
        diff = abs(self._current_az - self._signal_az) % 360
        if diff > 180:
            diff = 360 - diff
        # Cardioid-like pattern: max at diff=0
        import math
        gain_db = 30 * math.cos(math.radians(diff)) ** 2
        return gain_db
