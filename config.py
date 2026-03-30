"""
Configuration management for DF Signal App.
Persists settings to a JSON file.
"""

import json
import os
import logging
from dataclasses import dataclass, asdict, field
from typing import List, Dict

logger = logging.getLogger(__name__)

CONFIG_FILE = "df_config.json"


@dataclass
class RotorConfig:
    port: str = "COM1"
    baud: int = 9600
    min_az: float = 0.0
    max_az: float = 360.0
    step_deg: float = 5.0
    dwell_sec: float = 1.5       # seconds to wait at each step before sampling
    settle_sec: float = 0.5      # extra settle time after arriving
    antenna_offset: float = 0.0  # degrees added to azimuth for antenna mounting offset
    speed_cmd: str = ""          # optional speed prefix command (protocol extension)
    connection_timeout: float = 3.0


@dataclass
class SDRConfig:
    base_url: str = "http://localhost:9901"
    ws_url: str = "ws://localhost:9901/api/v1/spectrum"
    frequency_hz: float = 145_000_000.0   # 145 MHz default
    bandwidth_hz: float = 200_000.0
    gain_db: float = 30.0
    squelch_db: float = -90.0
    fft_size: int = 2048
    sample_rate: float = 2_400_000.0
    api_version: str = "v1"
    # Power measurement: number of FFT frames averaged per rotor position
    power_avg_frames: int = 10
    # Frequency span for power integration (Hz), 0 = full span
    power_integration_bw: float = 0.0


@dataclass
class DFConfig:
    num_scan_averages: int = 1          # how many complete scans to average
    peak_threshold_db: float = 6.0     # minimum peak above noise floor to consider valid
    auto_scan_on_connect: bool = False
    save_scan_results: bool = True
    results_dir: str = "scan_results"
    export_csv: bool = True


@dataclass
class SchedulerTask:
    id: str = ""
    name: str = ""
    cron_expr: str = ""           # e.g. "0 8 * * *" for 08:00 daily
    enabled: bool = True
    frequency_hz: float = 0.0    # if 0, use current SDR frequency
    scan_range_override: bool = False
    scan_min_az: float = 0.0
    scan_max_az: float = 360.0


@dataclass
class AppConfig:
    rotor: RotorConfig = field(default_factory=RotorConfig)
    sdr: SDRConfig = field(default_factory=SDRConfig)
    df: DFConfig = field(default_factory=DFConfig)
    scheduler_tasks: List[Dict] = field(default_factory=list)

    # UI preferences
    theme: str = "dark"
    spectrum_update_ms: int = 50       # spectrum refresh interval
    waterfall_lines: int = 200
    polar_show_history: bool = True
    polar_history_count: int = 5       # faded historical scans shown
    log_level: str = "INFO"
    window_geometry: str = ""

    def save(self):
        try:
            data = asdict(self)
            with open(CONFIG_FILE, "w") as f:
                json.dump(data, f, indent=2)
            logger.debug("Config saved to %s", CONFIG_FILE)
        except Exception as e:
            logger.error("Failed to save config: %s", e)

    @classmethod
    def load(cls) -> "AppConfig":
        if not os.path.exists(CONFIG_FILE):
            return cls()
        try:
            with open(CONFIG_FILE, "r") as f:
                data = json.load(f)
            cfg = cls()
            # Rotor
            if "rotor" in data:
                cfg.rotor = RotorConfig(**{k: v for k, v in data["rotor"].items()
                                           if k in RotorConfig.__dataclass_fields__})
            # SDR
            if "sdr" in data:
                cfg.sdr = SDRConfig(**{k: v for k, v in data["sdr"].items()
                                       if k in SDRConfig.__dataclass_fields__})
            # DF
            if "df" in data:
                cfg.df = DFConfig(**{k: v for k, v in data["df"].items()
                                     if k in DFConfig.__dataclass_fields__})
            # Scheduler tasks
            if "scheduler_tasks" in data:
                cfg.scheduler_tasks = data["scheduler_tasks"]
            # UI
            for key in ("theme", "spectrum_update_ms", "waterfall_lines",
                        "polar_show_history", "polar_history_count",
                        "log_level", "window_geometry"):
                if key in data:
                    setattr(cfg, key, data[key])
            logger.info("Config loaded from %s", CONFIG_FILE)
            return cfg
        except Exception as e:
            logger.warning("Failed to load config (%s), using defaults.", e)
            return cls()
