"""Runtime configuration and persisted user settings."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

APP_NAME = "RoadPulse CV"
SETTINGS_FILE = os.path.join("data", "settings.json")


@dataclass
class Config:
    # input
    camera: int = 0
    video: str = ""
    demo: bool = True
    autostart: str = "demo"          # demo | camera | video | none
    width: int = 640
    fps: float = 30.0
    speed_kmh: float = 32.0          # assumed speed for demo / video files

    # gps
    gps_port: str = ""
    gps_baud: int = 9600
    base_lat: float = 12.9756
    base_lng: float = 77.6068

    # behaviour
    units: str = "metric"
    sensitivity: float = 1.0
    confirm_frames: int = 4
    beep: bool = True

    # storage / output
    db_path: str = os.path.join("data", "roadpulse.db")
    export_dir: str = "exports"

    # headless
    headless: bool = False
    seconds: float = 0.0
    out_video: str = ""
    open_map: bool = False

    @property
    def speed_mps(self) -> float:
        return max(0.0, self.speed_kmh) / 3.6


PERSISTED = {
    "units",
    "sensitivity",
    "confirm_frames",
    "beep",
    "camera",
    "speed_kmh",
    "gps_port",
    "gps_baud",
    "base_lat",
    "base_lng",
    "width",
}


def load_settings(cfg: Config, path: str = SETTINGS_FILE) -> Config:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return cfg
    valid = {f.name for f in fields(Config)}
    for key, value in data.items():
        if key in valid and key in PERSISTED and value is not None:
            setattr(cfg, key, value)
    return cfg


def save_settings(cfg: Config, path: str = SETTINGS_FILE) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = {k: v for k, v in asdict(cfg).items() if k in PERSISTED}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)


def ensure_dirs(cfg: Config) -> None:
    for path in (cfg.db_path, os.path.join(cfg.export_dir, "x")):
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
