"""The detection pipeline shared by the desktop UI and headless mode.

One call to :meth:`Pipeline.step` reads a frame, runs the CV detector, turns new
detections into world-coordinate hazards, and refreshes the list of hazards in
front of the vehicle.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import cv2
import numpy as np

from .config import Config
from .detector import PotholeDetector
from .geo import destination
from .gps import DeadReckoner, DemoRoute, NmeaGps, Pose
from .simulator import SyntheticRoad
from .store import Store


@dataclass
class FrameInfo:
    frame: np.ndarray
    detections: list = field(default_factory=list)
    pose: Optional[Pose] = None
    ahead: list = field(default_factory=list)
    new_hazards: list = field(default_factory=list)
    alert: Optional[dict] = None
    fps: float = 0.0
    trip_m: float = 0.0
    frame_index: int = 0
    timestamp: float = 0.0


class Pipeline:
    def __init__(self, cfg: Config, store: Store | None = None) -> None:
        self.cfg = cfg
        self.store = store or Store(cfg.db_path, dedupe_m=9.0)
        self.units = cfg.units
        self.sensitivity = float(cfg.sensitivity)
        self.speed_kmh = float(cfg.speed_kmh)
        self.detector = PotholeDetector(
            width=cfg.width,
            sensitivity=cfg.sensitivity,
            confirm_frames=cfg.confirm_frames,
        )
        self.source_name = "idle"
        self.pose = Pose(cfg.base_lat, cfg.base_lng, 90.0, cfg.speed_kmh, False, "idle", 99.0)
        self.ahead: list[dict] = []
        self.alert: Optional[dict] = None
        self.trip_m = 0.0
        self.fps = 0.0
        self.frame_index = 0
        self.last_frame: Optional[np.ndarray] = None
        self.session_hazards = 0

        self.on_alert: Optional[Callable[[dict], None]] = None
        self.on_new_hazard: Optional[Callable[[dict], None]] = None

        self._road: Optional[SyntheticRoad] = None
        self._route: Optional[DemoRoute] = None
        self._dr: Optional[DeadReckoner] = None
        self._gps: Optional[NmeaGps] = None
        self._cap: Optional[cv2.VideoCapture] = None
        self._video_fps = 30.0
        self._last_wall = 0.0
        self._fps_stamp = time.perf_counter()
        self._fps_count = 0
        self._alert_seen: dict[int, float] = {}
        self._paused = False
        self._started = False

    # ------------------------------------------------------------------
    def start(self, kind: str = "demo", path: str = "") -> bool:
        self.stop()
        self.source_name = kind
        self.cfg.autostart = kind
        self._started = False
        self.alert = None
        self.ahead = []
        self._alert_seen.clear()
        self.detector.reset()

        if kind == "demo":
            # a demo run is a fresh, repeatable drive; keep camera/manual data
            self.store.clear("demo")
            self._road = SyntheticRoad(640, 360, self.cfg.speed_kmh)
            self._route = DemoRoute(speed_kmh=self.cfg.speed_kmh)
            self._dr = None
            self._started = True
            self.pose = self._route.pose(self.cfg.speed_kmh)
            return True

        if kind == "video" and path:
            cap = cv2.VideoCapture(path)
            if not cap.isOpened():
                return False
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            self._video_fps = fps if 5.0 <= fps <= 120.0 else 30.0
        elif kind == "camera":
            cap = cv2.VideoCapture(int(self.cfg.camera) if str(self.cfg.camera).isdigit() else self.cfg.camera)
            if not cap.isOpened():
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        else:
            return False

        self._cap = cap
        self._dr = DeadReckoner(self.cfg.base_lat, self.cfg.base_lng, heading=90.0)
        if self.cfg.gps_port:
            self._gps = NmeaGps(self.cfg.gps_port, self.cfg.gps_baud)
            self._gps.start()
        self._last_wall = time.time()
        self._started = True
        return True

    def stop(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
        if self._gps is not None:
            self._gps.stop()
            self._gps = None
        self._started = False

    def close(self) -> None:
        self.stop()
        self.store.close()

    @property
    def running(self) -> bool:
        return self._started

    # ------------------------------------------------------------------
    def step(self) -> Optional[FrameInfo]:
        if not self._started or self._paused:
            return None
        frame, dt = self._read()
        if frame is None:
            return None

        speed_mps = max(0.0, self.speed_kmh) / 3.6
        self.pose = self._update_pose(dt, speed_mps)
        self.trip_m += speed_mps * dt

        detections = self.detector.detect(frame, speed_mps)
        new_hazards: list[dict] = []
        for det in detections:
            if not det.is_new:
                continue
            lat, lng = destination(self.pose.lat, self.pose.lng, self.pose.heading,
                                   max(2.0, det.distance_m))
            hazard_id, is_new = self.store.add(
                kind=det.kind,
                lat=lat,
                lng=lng,
                severity=det.severity,
                confidence=det.confidence,
                source="demo" if self.source_name == "demo" else "camera",
            )
            row = self.store.get(hazard_id)
            if row is None:
                continue
            item = dict(row)
            item["distance_m"] = det.distance_m
            new_hazards.append(item)
            if is_new:
                self.session_hazards += 1
                if self.on_new_hazard is not None:
                    try:
                        self.on_new_hazard(item)
                    except Exception:
                        pass

        self.ahead = self.store.ahead(self.pose.lat, self.pose.lng, self.pose.heading,
                                      radius=60.0)
        self.alert = self.ahead[0] if self.ahead else None

        if (self.alert is not None and self.on_alert is not None
                and self.alert["distance_m"] <= 45.0):
            hid = int(self.alert["id"])
            now = time.time()
            last = self._alert_seen.get(hid, 0.0)
            if now - last > 7.0:
                self._alert_seen[hid] = now
                try:
                    self.on_alert(self.alert)
                except Exception:
                    pass

        self.frame_index += 1
        self._fps_count += 1
        elapsed = time.perf_counter() - self._fps_stamp
        if elapsed >= 0.5:
            self.fps = self._fps_count / elapsed
            self._fps_count = 0
            self._fps_stamp = time.perf_counter()

        self.last_frame = frame
        return FrameInfo(
            frame=frame,
            detections=detections,
            pose=self.pose,
            ahead=self.ahead,
            new_hazards=new_hazards,
            alert=self.alert,
            fps=self.fps,
            trip_m=self.trip_m,
            frame_index=self.frame_index,
            timestamp=time.time(),
        )

    # ------------------------------------------------------------------
    def _read(self) -> tuple[Optional[np.ndarray], float]:
        if self.source_name == "demo":
            dt = 1.0 / max(5.0, min(60.0, self.cfg.fps))
            if self._road is not None:
                return self._road.next_frame(dt), dt
            return None, dt

        cap = self._cap
        if cap is None:
            return None, 1.0 / 30.0
        ok, frame = cap.read()
        if not ok or frame is None:
            return None, 1.0 / 30.0
        if self.source_name == "video":
            return frame, 1.0 / self._video_fps
        now = time.time()
        dt = now - self._last_wall if self._last_wall else 1.0 / 30.0
        self._last_wall = now
        return frame, max(1.0 / 120.0, min(0.2, dt))

    def _update_pose(self, dt: float, speed_mps: float) -> Pose:
        if self.source_name == "demo" and self._route is not None:
            self._route.speed_kmh = self.speed_kmh
            self._route.advance(speed_mps * dt)
            return self._route.pose(self.speed_kmh)

        if self._gps is not None:
            gps = self._gps.current()
            if gps.ok and gps.lat and gps.lng:
                gps.speed_kmh = gps.speed_kmh if gps.speed_kmh > 2.0 else self.speed_kmh
                return gps

        if self._dr is None:
            self._dr = DeadReckoner(self.cfg.base_lat, self.cfg.base_lng, 90.0)
        pose = self._dr.advance(speed_mps * dt)
        pose.speed_kmh = self.speed_kmh
        return pose

    # ------------------------------------------------------------------
    def set_sensitivity(self, value: float) -> float:
        self.sensitivity = max(0.4, min(2.5, float(value)))
        self.detector.set_sensitivity(self.sensitivity)
        self.cfg.sensitivity = self.sensitivity
        return self.sensitivity

    def set_speed(self, value: float) -> float:
        self.speed_kmh = max(1.0, min(160.0, float(value)))
        self.cfg.speed_kmh = self.speed_kmh
        return self.speed_kmh

    def set_units(self, units: str) -> str:
        self.units = "imperial" if units == "imperial" else "metric"
        self.cfg.units = self.units
        return self.units

    def set_paused(self, paused: bool) -> bool:
        self._paused = bool(paused)
        return self._paused

    @property
    def paused(self) -> bool:
        return self._paused

    def stats(self) -> dict:
        stats = self.store.stats()
        stats.update(
            {
                "distance_m": self.trip_m,
                "fps": self.fps,
                "session": self.session_hazards,
                "source": self.source_name,
            }
        )
        return stats

    def snapshot(self, frame: np.ndarray | None = None, out_dir: str = "exports") -> str:
        os.makedirs(out_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(out_dir, f"snapshot_{stamp}_{self.frame_index:05d}.png")
        img = frame if frame is not None else self.last_frame
        if img is None:
            raise RuntimeError("no frame to save yet")
        cv2.imwrite(path, img)
        return path
