"""
Rot1Prog rotor controller.

Rot1Prog is a simple ASCII serial protocol widely used by azimuth-only
rotators (G-450, G-650, etc.) via RS-232.

Protocol summary:
  Query position : send  "C2\r\n"
                   recv  "+0XXX.X+0000.0\r\n"  (az + el placeholder)
  Move to az     : send  "M XXX.X\r\n"
  Stop           : send  "S\r\n"
  Position format: degrees, one decimal, zero-padded to 5 chars + sign

The class runs a background thread that:
  - Polls the rotor position every ~250 ms
  - Executes queued move / stop commands
  - Enforces the configured min/max azimuth range
"""

import threading
import time
import queue
import logging
from typing import Optional, Callable

try:
    import serial
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

logger = logging.getLogger(__name__)


class RotorController:
    POLL_INTERVAL = 0.25   # seconds between position polls
    CMD_TIMEOUT   = 2.0    # seconds for a serial write/read to complete
    MOVE_TOLERANCE = 2.0   # degrees: within this = "at target"

    def __init__(self, config):
        self.cfg = config
        self._serial: Optional["serial.Serial"] = None
        self._lock = threading.Lock()
        self._cmd_queue: queue.Queue = queue.Queue()

        self._azimuth: float = 0.0
        self._target_az: Optional[float] = None
        self._moving: bool = False
        self._connected: bool = False

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Callbacks (set by UI layer)
        self.on_position: Optional[Callable[[float], None]] = None
        self.on_status:   Optional[Callable[[str], None]]   = None
        self.on_error:    Optional[Callable[[str], None]]    = None

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def connect(self) -> bool:
        if not SERIAL_AVAILABLE:
            self._emit_error("pyserial not installed. Run: pip install pyserial")
            return False
        try:
            self._serial = serial.Serial(
                port=self.cfg.port,
                baudrate=self.cfg.baud,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=self.CMD_TIMEOUT,
                write_timeout=self.CMD_TIMEOUT,
            )
            self._connected = True
            logger.info("Rotor connected on %s @ %d baud", self.cfg.port, self.cfg.baud)
            self._start_thread()
            self._emit_status("Conectado")
            return True
        except Exception as e:
            self._emit_error(f"Error al conectar rotor: {e}")
            return False

    def disconnect(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        with self._lock:
            if self._serial and self._serial.is_open:
                try:
                    self._serial.close()
                except Exception:
                    pass
        self._connected = False
        self._emit_status("Desconectado")

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def azimuth(self) -> float:
        return self._azimuth

    @property
    def moving(self) -> bool:
        return self._moving

    def move_to(self, azimuth: float):
        """Queue a move command to the given azimuth (range-limited)."""
        az = self._clamp(azimuth)
        self._target_az = az
        self._cmd_queue.put(("MOVE", az))
        logger.debug("Queued MOVE -> %.1f°", az)

    def stop(self):
        """Queue an immediate stop command."""
        self._target_az = None
        self._cmd_queue.put(("STOP", None))

    def update_config(self, config):
        """Update range/offset config on the fly (no reconnect needed)."""
        self.cfg = config

    # ------------------------------------------------------------------ #
    # Internal                                                             #
    # ------------------------------------------------------------------ #

    def _clamp(self, az: float) -> float:
        return max(self.cfg.min_az, min(self.cfg.max_az, az))

    def _start_thread(self):
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop_event.is_set():
            # Drain command queue first
            try:
                cmd, arg = self._cmd_queue.get_nowait()
                self._exec_cmd(cmd, arg)
            except queue.Empty:
                pass

            # Poll position
            pos = self._query_position()
            if pos is not None:
                self._azimuth = pos + self.cfg.antenna_offset
                self._update_moving_state()
                if self.on_position:
                    self.on_position(self._azimuth)

            time.sleep(self.POLL_INTERVAL)

    def _exec_cmd(self, cmd: str, arg):
        if cmd == "MOVE":
            self._send(f"M {arg:05.1f}\r\n")
            self._moving = True
        elif cmd == "STOP":
            self._send("S\r\n")
            self._moving = False

    def _query_position(self) -> Optional[float]:
        resp = self._send_recv("C2\r\n")
        if resp is None:
            return None
        # Expected: "+0XXX.X+0000.0" or similar
        try:
            resp = resp.strip()
            # Try standard Rot1Prog format: first field is azimuth
            # Can start with '+' or be plain digits
            if "+" in resp:
                parts = resp.split("+")
                parts = [p for p in parts if p]
                az_str = parts[0].strip()
            else:
                az_str = resp.split()[0]
            return float(az_str)
        except Exception:
            # Try alternate: plain float
            try:
                return float(resp.split()[0])
            except Exception:
                logger.warning("Cannot parse rotor response: %r", resp)
                return None

    def _update_moving_state(self):
        if self._target_az is not None:
            diff = abs(self._azimuth - (self._target_az + self.cfg.antenna_offset))
            if diff <= self.MOVE_TOLERANCE:
                self._moving = False
                self._target_az = None
        # If nothing in queue and no target, ensure moving=False
        if self._target_az is None:
            self._moving = False

    def _send(self, cmd: str):
        with self._lock:
            if not self._serial or not self._serial.is_open:
                return
            try:
                self._serial.write(cmd.encode("ascii"))
                self._serial.flush()
            except Exception as e:
                self._emit_error(f"Error escritura serial: {e}")
                self._connected = False

    def _send_recv(self, cmd: str) -> Optional[str]:
        with self._lock:
            if not self._serial or not self._serial.is_open:
                return None
            try:
                self._serial.reset_input_buffer()
                self._serial.write(cmd.encode("ascii"))
                self._serial.flush()
                raw = self._serial.readline()
                return raw.decode("ascii", errors="ignore")
            except Exception as e:
                self._emit_error(f"Error comunicación serial: {e}")
                self._connected = False
                return None

    def _emit_status(self, msg: str):
        if self.on_status:
            self.on_status(msg)

    def _emit_error(self, msg: str):
        logger.error(msg)
        if self.on_error:
            self.on_error(msg)


# ------------------------------------------------------------------ #
# Simulation stub – used when no hardware is connected               #
# ------------------------------------------------------------------ #

class SimulatedRotor:
    """Drop-in replacement for RotorController for testing without hardware."""

    SPEED = 20.0   # degrees per second

    def __init__(self, config):
        self.cfg = config
        self._azimuth = 0.0
        self._target: Optional[float] = None
        self._moving = False
        self._connected = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.on_position: Optional[Callable[[float], None]] = None
        self.on_status:   Optional[Callable[[str], None]]   = None
        self.on_error:    Optional[Callable[[str], None]]    = None

    def connect(self) -> bool:
        self._connected = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if self.on_status:
            self.on_status("Simulado – conectado")
        return True

    def disconnect(self):
        self._stop_event.set()
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def azimuth(self) -> float:
        return self._azimuth

    @property
    def moving(self) -> bool:
        return self._moving

    def move_to(self, azimuth: float):
        az = max(self.cfg.min_az, min(self.cfg.max_az, azimuth))
        self._target = az
        self._moving = True

    def stop(self):
        self._target = None
        self._moving = False

    def update_config(self, config):
        self.cfg = config

    def _run(self):
        last = time.time()
        while not self._stop_event.is_set():
            now = time.time()
            dt = now - last
            last = now
            if self._target is not None:
                diff = self._target - self._azimuth
                if abs(diff) <= 1.0:
                    self._azimuth = self._target
                    self._target = None
                    self._moving = False
                else:
                    self._azimuth += self.SPEED * dt * (1 if diff > 0 else -1)
            if self.on_position:
                self.on_position(self._azimuth)
            time.sleep(0.1)
