#!/usr/bin/env python3
"""RoadPulse CV - single-file build.

Pothole and hump detection for a dashcam, with a desktop cockpit, a hazard
log, a local assistant and a demo drive.  Generated from the modular package
in this project; both builds are equivalent.

    python roadpulse_single.py
    python roadpulse_single.py --camera 0
    python roadpulse_single.py --video drive.mp4
    python roadpulse_single.py --demo --headless --seconds 20 --out run.mp4

Requires: numpy, opencv-python, Pillow (pyserial only for a serial GPS).
"""
import sys
import types

_PKG = "roadpulse"
_pkg = types.ModuleType(_PKG)
_pkg.__path__ = []
sys.modules[_PKG] = _pkg


def _load(name, source):
    module = types.ModuleType(_PKG + "." + name)
    module.__package__ = _PKG
    sys.modules[module.__name__] = module
    setattr(_pkg, name, module)
    exec(compile(source, "<roadpulse/" + name + ".py>", "exec"), module.__dict__)
    return module


# ---------------------------------------------------------------- geo.py
_load("geo", r'''"""Small geographic helpers used by the store, radar, and map."""
from __future__ import annotations

import math

EARTH_R = 6371000.0


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(a)))


def bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Initial bearing from point 1 to point 2, degrees clockwise from north."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination(lat: float, lng: float, heading: float, distance_m: float) -> tuple[float, float]:
    """Move a point by distance_m along a compass heading."""
    if distance_m == 0:
        return lat, lng
    d = distance_m / EARTH_R
    br = math.radians(heading)
    p1 = math.radians(lat)
    l1 = math.radians(lng)
    p2 = math.asin(
        math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(br)
    )
    l2 = l1 + math.atan2(
        math.sin(br) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def angle_diff(a: float, b: float) -> float:
    """Smallest signed difference a-b in degrees (-180..180)."""
    return (a - b + 540.0) % 360.0 - 180.0


def fmt_dist(metres: float, units: str = "metric") -> str:
    if metres is None:
        return "-"
    if units == "imperial":
        feet = metres * 3.28084
        if feet < 1000:
            return f"{feet:.0f} ft"
        return f"{metres / 1609.344:.1f} mi"
    if metres < 1000:
        return f"{metres:.0f} m"
    return f"{metres / 1000:.1f} km"


def fmt_speed(kmh: float, units: str = "metric") -> str:
    if kmh is None:
        return "-"
    if units == "imperial":
        return f"{kmh * 0.621371:.0f} mph"
    return f"{kmh:.0f} km/h"


def speed_value(kmh: float, units: str = "metric") -> float:
    return kmh * 0.621371 if units == "imperial" else kmh
''')

# ---------------------------------------------------------------- config.py
_load("config", r'''"""Runtime configuration and persisted user settings."""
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
''')

# ---------------------------------------------------------------- detector.py
_load("detector", r'''"""Classical-CV pothole detector.

A pothole is a dark, roughly horizontal blob on the road surface.  The pipeline
looks for regions that are darker than their local surroundings *and* that
survive a black-hat morphology pass (which responds to dark blobs smaller than
the kernel).  Candidates are filtered on geometry and contrast, then tracked
across frames so a single pothole is reported once instead of 30 times a second.

This is deliberately dependency-light: OpenCV + NumPy only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

import cv2
import numpy as np


@dataclass
class Detection:
    track_id: int
    bbox: Tuple[int, int, int, int]      # x, y, w, h in the frame
    score: float                         # 0..100
    confidence: float                    # 0..1
    severity: str                        # low | medium | high
    distance_m: float
    area_ratio: float                    # blob area / ROI area
    hits: int = 1
    is_new: bool = False
    kind: str = "pothole"

    def as_dict(self) -> dict:
        return {
            "track_id": self.track_id,
            "bbox": list(self.bbox),
            "score": round(self.score, 1),
            "confidence": round(self.confidence, 3),
            "severity": self.severity,
            "distance_m": round(self.distance_m, 1),
            "area_ratio": round(self.area_ratio, 5),
            "hits": self.hits,
            "kind": self.kind,
        }


SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}


class PotholeDetector:
    def __init__(
        self,
        width: int = 640,
        sensitivity: float = 1.0,
        confirm_frames: int = 4,
        roi_top: float = 0.46,
        horizon_ratio: float = 0.44,
        camera_height_m: float = 1.25,
    ) -> None:
        self.width = int(width)
        self.sensitivity = max(0.4, min(2.5, float(sensitivity)))
        self.confirm_frames = max(1, int(confirm_frames))
        self.roi_top = max(0.0, min(0.8, roi_top))
        self.horizon_ratio = max(0.2, min(0.7, horizon_ratio))
        self.camera_height_m = camera_height_m
        self._tracks: dict[int, dict] = {}
        self._next_id = 1
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        self.detect_humps = True
        self.hump_confidence = 0.0

    def set_sensitivity(self, value: float) -> None:
        self.sensitivity = max(0.4, min(2.5, float(value)))

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1

    # ------------------------------------------------------------------
    def detect(self, frame: np.ndarray, speed_mps: float = 0.0) -> list[Detection]:
        if frame is None or getattr(frame, "size", 0) == 0:
            return []
        h0, w0 = frame.shape[:2]
        if w0 != self.width:
            frame = cv2.resize(
                frame, (self.width, max(1, int(round(h0 * self.width / w0)))),
                interpolation=cv2.INTER_AREA,
            )
        h, w = frame.shape[:2]
        top = int(h * self.roi_top)
        roi = frame[top:h, :]
        rh, rw = roi.shape[:2]
        if rh < 50 or rw < 50:
            return []

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        gray = cv2.medianBlur(gray, 5)          # kill asphalt speckle
        gray = cv2.GaussianBlur(gray, (3, 3), 0)
        clahe = self._clahe.apply(gray)

        # 1. local darkness: how much darker than a wide blur
        bg = cv2.GaussianBlur(clahe, (0, 0), max(8.0, rw * 0.02))
        darker = cv2.subtract(bg, clahe)
        dark_thr = max(8.0, 20.0 / math.sqrt(self.sensitivity))
        mask = (darker >= dark_thr).astype(np.uint8) * 255

        # 2. black-hat: blobs smaller than the kernel
        k = max(9, int(rw * 0.033) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        blackhat = cv2.morphologyEx(clahe, cv2.MORPH_BLACKHAT, kernel)
        hat_thr = max(8.0, 18.0 / math.sqrt(self.sensitivity))
        mask &= (blackhat >= hat_thr).astype(np.uint8) * 255

        # 3. road-only trapezoid
        road = np.zeros_like(mask)
        poly = np.array(
            [
                [int(rw * 0.02), rh],
                [int(rw * 0.98), rh],
                [int(rw * 0.70), 0],
                [int(rw * 0.30), 0],
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(road, [poly], 255)
        mask = cv2.bitwise_and(mask, road)

        close_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        open_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, open_k)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, close_k)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        roi_area = float(rw * rh)
        horizon = h * self.horizon_ratio
        focal = w * 1.15

        raw: list[Detection] = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < roi_area * 0.0010:
                continue
            x, y, bw, bh = cv2.boundingRect(contour)
            if bw < 14 or bh < 6:
                continue
            if y + bh >= rh - 3:          # clipped by the bottom edge
                continue
            aspect = bw / float(bh)
            if aspect < 0.9 or aspect > 7.0:
                continue
            if y + bh < rh * 0.10:
                continue
            solidity = area / float(max(1, bw * bh))
            if solidity < 0.45:
                continue

            pad = max(6, int(bw * 0.28))
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(rw, x + bw + pad), min(rh, y + bh + pad)
            ring = clahe[y0:y1, x0:x1]
            inside = clahe[y:y + bh, x:x + bw]
            if ring.size == 0 or inside.size == 0:
                continue
            contrast = float(ring.mean()) - float(inside.mean())
            if contrast < max(12.0, 25.0 / self.sensitivity):
                continue
            if float(inside.mean()) > 62.0 + 16.0 * (self.sensitivity - 1.0):
                continue
            hat_inside = float(blackhat[y:y + bh, x:x + bw].mean())
            if hat_inside < 22.0 / math.sqrt(self.sensitivity):
                continue

            ratio = area / roi_area
            score = contrast * 1.4 + min(ratio * 1400.0, 34.0) + solidity * 18.0
            score = max(0.0, min(100.0, score))
            confidence = max(0.35, min(0.96, 0.40 + (score - 18.0) / 110.0))

            y_bottom = top + y + bh
            distance = focal * self.camera_height_m / max(8.0, float(y_bottom - horizon))
            distance = max(2.5, min(45.0, distance))

            if distance < 12 or ratio > 0.035:
                severity = "high"
            elif distance < 26 or ratio > 0.012:
                severity = "medium"
            else:
                severity = "low"

            raw.append(
                Detection(
                    track_id=0,
                    bbox=(x, top + y, bw, bh),
                    score=score,
                    confidence=confidence,
                    severity=severity,
                    distance_m=distance,
                    area_ratio=ratio,
                )
            )

        if self.detect_humps:
            raw.extend(
                self._hump_candidates(clahe, rw, rh, top, horizon, focal)
            )

        raw = suppress_overlaps(raw)
        detections = self._track(raw)
        detections.sort(key=lambda d: d.distance_m)
        return detections

    # ------------------------------------------------------------------
    def _hump_candidates(self, clahe: np.ndarray, rw: int, rh: int,
                         top: int, horizon: float, focal: float) -> list[Detection]:
        """Speed humps read as a wide, short, brightly painted band."""
        blur = cv2.GaussianBlur(clahe, (5, 5), 0)
        thr = max(132.0, float(np.percentile(blur, 96)))
        if thr > 232.0:
            return []
        mask_raw = (blur >= thr).astype(np.uint8)
        mask = mask_raw * 255

        road = np.zeros_like(mask)
        poly = np.array(
            [
                [int(rw * 0.02), rh],
                [int(rw * 0.98), rh],
                [int(rw * 0.70), 0],
                [int(rw * 0.30), 0],
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(road, [poly], 255)
        mask = cv2.bitwise_and(mask, road)
        mask = cv2.morphologyEx(
            mask, cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (max(19, (rw // 16) | 1), 5)),
        )
        mask = cv2.morphologyEx(
            mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        )

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out: list[Detection] = []
        for contour in contours:
            x, y, bw, bh = cv2.boundingRect(contour)
            if bw < max(64, int(rw * 0.13)) or bh < 2:
                continue
            aspect = bw / float(bh)
            if aspect < 2.4:
                continue
            area = cv2.contourArea(contour)
            if area < bw * bh * 0.30:
                continue
            yb = y + bh
            if yb < rh * 0.05 or yb >= rh - 2:
                continue
            inside = clahe[y:y + bh, x:x + bw]
            if inside.size == 0:
                continue
            mean_in = float(inside.mean())
            if mean_in < 118.0:
                continue

            # Paint is solid: a stripe row must be mostly bright, not speckled.
            patch = mask_raw[y:y + bh, x:x + bw]
            if patch.size == 0:
                continue
            rowfrac = patch.mean(axis=1)
            solid_rows = int((rowfrac >= 0.40).sum())
            if solid_rows < 2 or float(rowfrac.max()) < 0.52:
                continue

            above = clahe[max(0, y - 9):y, x:x + bw]
            if above.size and mean_in - float(above.mean()) < 20.0:
                continue

            distance = focal * self.camera_height_m / max(6.0, float(top + yb) - horizon)
            distance = max(3.0, min(60.0, distance))
            if distance < 15.0:
                severity = "high"
            elif distance < 27.0:
                severity = "medium"
            else:
                severity = "low"

            width_score = min(1.0, (bw / float(rw)) / 0.62)
            bright_score = min(1.0, (mean_in - 118.0) / 90.0)
            score = min(100.0, 38.0 + 44.0 * width_score + 18.0 * bright_score)
            confidence = max(0.42, min(0.93, 0.42 + 0.34 * width_score + 0.17 * bright_score))

            out.append(
                Detection(
                    track_id=0,
                    bbox=(x, top + y, bw, bh),
                    score=score,
                    confidence=confidence,
                    severity=severity,
                    distance_m=distance,
                    area_ratio=(bw * bh) / float(rw * rh),
                    kind="hump",
                )
            )
        return out

    # ------------------------------------------------------------------
    def _track(self, detections: list[Detection]) -> list[Detection]:
        """Match blobs to existing tracks and flag newly confirmed ones."""
        assigned: set[int] = set()
        for det in detections:
            cx = det.bbox[0] + det.bbox[2] / 2.0
            cy = det.bbox[1] + det.bbox[3] / 2.0
            match_id: Optional[int] = None
            best_iou = 0.0
            best_d = 1e9
            for tid, st in self._tracks.items():
                if tid in assigned or st["kind"] != det.kind:
                    continue
                if det.kind == "hump":
                    # humps grow explosively; match on overlap, not centre distance
                    iou = _box_overlap(det.bbox, (st["x0"], st["y0"], st["w"], st["h"]))
                    if iou > 0.40 and iou > best_iou:
                        match_id, best_iou = tid, iou
                    continue
                d = math.hypot(cx - st["cx"], cy - st["cy"])
                limit = max(46.0, det.bbox[2] * 1.4)
                if d <= limit and d < best_d:
                    match_id, best_d = tid, d

            if match_id is None:
                tid = self._next_id
                self._next_id += 1
                self._tracks[tid] = {
                    "cx": cx,
                    "cy": cy,
                    "x0": det.bbox[0],
                    "y0": det.bbox[1],
                    "w": det.bbox[2],
                    "h": det.bbox[3],
                    "hits": 1,
                    "miss": 0,
                    "confirmed": False,
                    "kind": det.kind,
                }
                det.track_id = tid
                det.hits = 1
            else:
                st = self._tracks[match_id]
                st["cx"] = 0.6 * st["cx"] + 0.4 * cx
                st["cy"] = 0.6 * st["cy"] + 0.4 * cy
                x0, y0, w, h = det.bbox
                if det.kind == "hump":
                    st["x0"] = min(st["x0"], x0)
                    st["y0"] = min(st["y0"], y0)
                    st["w"] = max(st["w"], w)
                    st["h"] = max(st["h"], h)
                else:
                    st["x0"], st["y0"], st["w"], st["h"] = x0, y0, w, h
                st["hits"] += 1
                st["miss"] = 0
                det.track_id = match_id
                det.hits = st["hits"]
                if st["hits"] >= self.confirm_frames and not st["confirmed"]:
                    st["confirmed"] = True
                    det.is_new = True

            assigned.add(det.track_id)

        for tid in list(self._tracks):
            if tid not in assigned:
                self._tracks[tid]["miss"] += 1
                if self._tracks[tid]["miss"] > 20:
                    del self._tracks[tid]

        return detections


def _box_overlap(a: tuple, b: tuple) -> float:
    """Intersection over the smaller box area (0..1)."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    return inter / float(max(1.0, min(aw * ah, bw * bh)))


def suppress_overlaps(items: list[Detection], iou_limit: float = 0.30) -> list[Detection]:
    """Cheap NMS so one pothole does not become two tracks."""
    kept: list[Detection] = []
    for det in sorted(items, key=lambda d: -d.score):
        ax, ay, aw, ah = det.bbox
        drop = False
        for other in kept:
            if other.kind != det.kind:
                continue
            bx, by, bw, bh = other.bbox
            ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
            iy = max(0, min(ay + ah, by + bh) - max(ay, by))
            inter = ix * iy
            if inter <= 0:
                continue
            union = aw * ah + bw * bh - inter
            if union > 0 and inter / float(union) > iou_limit:
                drop = True
                break
            # a small box mostly inside a bigger one is the same pothole
            if ix >= aw * 0.7 and iy >= ah * 0.7:
                drop = True
                break
        if not drop:
            kept.append(det)
    return kept


def draw_detections(
    frame: np.ndarray,
    detections: list[Detection],
    units: str = "metric",
    show_distance: bool = True,
) -> np.ndarray:
    """Draw boxes and labels. Returns the same array for convenience."""
    colours = {"low": (53, 230, 163), "medium": (36, 191, 251), "high": (113, 113, 251)}
    for det in detections:
        x, y, w, h = det.bbox
        if det.kind == "hump":
            colour = (231, 188, 92)          # cyan-ish, distinct from pothole rose
        else:
            colour = colours.get(det.severity, (200, 200, 200))
        thick = 3 if det.severity == "high" else 2
        cv2.rectangle(frame, (x, y), (x + w, y + h), colour, thick)
        label = f"{'HUMP' if det.kind == 'hump' else 'POTHOLE'} {int(round(det.confidence * 100))}%"
        if show_distance:
            label += f"  {det.distance_m:.0f}m"
        (tw, th), base = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.46, 1)
        ly = max(0, y - th - 8)
        cv2.rectangle(frame, (x, ly), (x + tw + 10, ly + th + base + 6), colour, -1)
        cv2.putText(
            frame,
            label,
            (x + 5, ly + th + 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.46,
            (10, 16, 24),
            1,
            cv2.LINE_AA,
        )
    return frame
''')

# ---------------------------------------------------------------- simulator.py
_load("simulator", r'''"""Synthetic dashcam footage used by the demo mode.

The renderer draws a perspective road, scrolling asphalt, lane markings and
potholes that approach the camera.  It lets the whole pipeline (detector, GPS,
hazard store, radar, map) run without a phone, a car, or a video file.
"""
from __future__ import annotations

import math

import cv2
import numpy as np


class SyntheticRoad:
    def __init__(
        self,
        width: int = 640,
        height: int = 360,
        speed_kmh: float = 32.0,
        seed: int = 7,
    ) -> None:
        self.w = int(width)
        self.h = int(height)
        self.speed = max(1.0, float(speed_kmh)) / 3.6
        self.rng = np.random.default_rng(seed)
        self.horizon = int(self.h * 0.44)
        self.focal = self.w * 1.15
        self.camera_height = 1.25
        self.distance = 0.0
        self.potholes: list[dict] = []
        self.humps: list[dict] = []
        self._spawn_accum = float(self.rng.uniform(22.0, 40.0))
        self._hump_accum = float(self.rng.uniform(50.0, 70.0))
        self._texture = self._make_texture(seed)
        self._sky, self._skyline = self._make_sky(seed)
        self._seed_potholes()
        self.humps.append({"along": 26.0, "lateral": 0.0, "width": 2.7})

    # ------------------------------------------------------------------
    def _make_texture(self, seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed + 1)
        th = self.h * 3
        tw = self.w
        coarse = rng.normal(101.0, 7.0, (max(2, th // 8), max(2, tw // 8)))
        coarse = np.clip(coarse, 72, 138).astype(np.float32)
        coarse = cv2.resize(coarse, (tw, th), interpolation=cv2.INTER_CUBIC)
        fine = rng.normal(0.0, 2.6, (th, tw))
        base = np.clip(coarse + fine, 25, 180).astype(np.uint8)
        return cv2.cvtColor(base, cv2.COLOR_GRAY2BGR)

    def _make_sky(self, seed: int) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
        rng = np.random.default_rng(seed + 2)
        sky = np.zeros((self.horizon, self.w, 3), dtype=np.uint8)
        for y in range(self.horizon):
            t = y / max(1, self.horizon - 1)
            sky[y, :] = (
                int(10 + 22 * t),
                int(14 + 26 * t),
                int(20 + 30 * t),
            )
        buildings = []
        x = 0
        while x < self.w:
            bw = int(rng.integers(14, 46))
            bh = int(rng.integers(8, max(10, self.horizon // 3)))
            shade = int(rng.integers(12, 26))
            cv2.rectangle(
                sky,
                (x, self.horizon - bh),
                (min(self.w - 1, x + bw), self.horizon),
                (shade, shade + 3, shade + 7),
                -1,
            )
            buildings.append((x, bw, bh))
            x += bw + int(rng.integers(4, 18))
        return sky, buildings

    def _seed_potholes(self) -> None:
        for along in (14.0, 33.0):
            self.potholes.append(self._new_pothole(along))

    def _new_pothole(self, along: float) -> dict:
        return {
            "along": float(along),
            "lateral": float(self.rng.uniform(-2.1, 2.1)),
            "radius": float(self.rng.uniform(0.24, 0.44)),
            "phase": float(self.rng.uniform(0, math.tau)),
            "crack": float(self.rng.uniform(0, 1)),
        }

    # ------------------------------------------------------------------
    def next_frame(self, dt: float = 1.0 / 30.0) -> np.ndarray:
        dt = max(0.001, min(0.2, float(dt)))
        step = self.speed * dt
        self.distance += step

        # scrolling asphalt
        th = self._texture.shape[0]
        off = int((self.distance * 42.0) % max(1, th - self.h))
        frame = self._texture[off:off + self.h].copy()
        frame[: self.horizon] = self._sky

        self._draw_road(frame)
        self._draw_lanes(frame)

        for pothole in self.potholes:
            pothole["along"] -= step
        self.potholes = [p for p in self.potholes if p["along"] > 1.2]

        for hump in self.humps:
            hump["along"] -= step
        self.humps = [h for h in self.humps if h["along"] > 1.0]

        self._spawn_accum -= step
        if self._spawn_accum <= 0:
            self.potholes.append(self._new_pothole(34.0 + float(self.rng.uniform(0, 12))))
            self._spawn_accum += float(self.rng.uniform(24.0, 40.0))

        self._hump_accum -= step
        if self._hump_accum <= 0:
            self.humps.append(
                {
                    "along": 52.0 + float(self.rng.uniform(0, 14)),
                    "lateral": float(self.rng.uniform(-0.4, 0.4)),
                    "width": float(self.rng.uniform(2.4, 3.0)),
                }
            )
            self._hump_accum += float(self.rng.uniform(65.0, 95.0))

        for hump in sorted(self.humps, key=lambda h: -h["along"]):
            self._draw_hump(frame, hump)
        for pothole in sorted(self.potholes, key=lambda p: -p["along"]):
            self._draw_pothole(frame, pothole)
        return frame

    # ------------------------------------------------------------------
    def _draw_road(self, frame: np.ndarray) -> None:
        poly = np.array(
            [
                [int(self.w * 0.02), self.h],
                [int(self.w * 0.98), self.h],
                [int(self.w * 0.60), self.horizon],
                [int(self.w * 0.40), self.horizon],
            ],
            dtype=np.int32,
        )
        mask = np.zeros((self.h, self.w), dtype=np.uint8)
        cv2.fillPoly(mask, [poly], 255)
        # darken the shoulders slightly, so the road reads as a surface
        frame[mask == 0] = (frame[mask == 0].astype(np.float32) * 0.72).astype(np.uint8)
        edge = np.array(
            [
                [int(self.w * 0.02), self.h],
                [int(self.w * 0.40), self.horizon],
                [int(self.w * 0.39), self.horizon],
                [int(self.w * 0.01), self.h],
            ],
            dtype=np.int32,
        )
        cv2.polylines(frame, [edge], True, (88, 90, 94), 2, cv2.LINE_AA)

    def _project(self, along: float, lateral: float) -> tuple[float, float, float]:
        y = self.horizon + self.focal * self.camera_height / max(0.5, along)
        x = self.w * 0.5 + lateral * self.focal / max(0.5, along)
        scale = self.focal / max(0.5, along)
        return x, y, scale

    def _draw_lanes(self, frame: np.ndarray) -> None:
        # continuous edge lines
        for lateral in (-3.0, 3.0):
            pts = []
            for d in range(3, 55, 3):
                x, y, scale = self._project(d, lateral)
                pts.append((x, y))
            if len(pts) > 1:
                cv2.polylines(
                    frame,
                    [np.array(pts, dtype=np.int32)],
                    False,
                    (135, 137, 140),
                    max(1, int(self.w * 0.003)),
                    cv2.LINE_AA,
                )

        # dashed centre line
        for start in np.arange(7.0, 60.0, 9.0):
            d1, d2 = start, start + 4.0
            x1, y1, s1 = self._project(d1, 0.0)
            x2, y2, s2 = self._project(d2, 0.0)
            half1 = max(0.6, s1 * 0.075)
            half2 = max(0.4, s2 * 0.075)
            poly = np.array(
                [
                    [x1 - half1, y1],
                    [x1 + half1, y1],
                    [x2 + half2, y2],
                    [x2 - half2, y2],
                ],
                dtype=np.int32,
            )
            cv2.fillPoly(frame, [poly], (196, 198, 190))

    def _draw_hump(self, frame: np.ndarray, hump: dict) -> None:
        """A raised band with painted stripes, seen in perspective."""
        near = hump["along"]
        far = hump["along"] + 1.5
        if near < 5.5 or near > 70:
            return
        half = float(hump["width"])
        lat = float(hump["lateral"])

        quad = []
        for d, sign in ((near, -1), (near, 1), (far, 1), (far, -1)):
            x, y, _ = self._project(d, lat + sign * half)
            quad.append([x, y])
        quad = np.array(quad, dtype=np.int32)

        # paint over asphalt instead of covering it, so it reads as a road band
        mask = np.zeros(frame.shape[:2], np.uint8)
        cv2.fillPoly(mask, [quad], 255)
        sel = mask > 0
        if sel.any():
            frame[sel] = (
                0.42 * np.array((126, 128, 132), np.float32)
                + 0.58 * frame[sel].astype(np.float32)
            ).astype(np.uint8)

        # two painted stripes across the band
        for t0, t1 in ((0.12, 0.40), (0.58, 0.86)):
            a = near + (far - near) * t0
            b = near + (far - near) * t1
            strip = []
            for d, sign in ((a, -1), (a, 1), (b, 1), (b, -1)):
                x, y, _ = self._project(d, lat + sign * half * 0.94)
                strip.append([x, y])
            strip = np.array(strip, dtype=np.int32)
            smask = np.zeros(frame.shape[:2], np.uint8)
            cv2.fillPoly(smask, [strip], 255)
            ssel = smask > 0
            if ssel.any():
                frame[ssel] = (
                    0.62 * np.array((208, 210, 206), np.float32)
                    + 0.38 * frame[ssel].astype(np.float32)
                ).astype(np.uint8)

        # shadow lip sells the height
        x1, y1, _ = self._project(near, lat - half)
        x2, _, _ = self._project(near, lat + half)
        cv2.line(frame, (int(x1), int(y1)), (int(x2), int(y1)),
                 (70, 72, 76), max(1, int(2.2 * self.focal / max(2.0, near) / 60)), cv2.LINE_AA)

    def _draw_pothole(self, frame: np.ndarray, pothole: dict) -> None:
        x, y, scale = self._project(pothole["along"], pothole["lateral"])
        rx = max(1.6, scale * pothole["radius"])
        ry = max(1.2, rx * 0.36)
        if y - ry > self.h or y < self.horizon:
            return

        pts = []
        for i in range(18):
            angle = math.tau * i / 18.0
            wobble = 1.0 + 0.14 * math.sin(i * 2.7 + pothole["phase"])
            pts.append(
                [
                    x + math.cos(angle) * rx * wobble,
                    y + math.sin(angle) * ry * wobble,
                ]
            )
        pts = np.array(pts, dtype=np.int32)
        cv2.fillPoly(frame, [pts], (20, 22, 26))
        cv2.polylines(frame, [pts], True, (58, 60, 64), 1, cv2.LINE_AA)

        inner = (int(rx * 0.55), int(ry * 0.5))
        if inner[0] > 0 and inner[1] > 0:
            cv2.ellipse(
                frame, (int(x), int(y)), inner, 0, 0, 360, (10, 11, 14), -1, cv2.LINE_AA
            )
            cv2.ellipse(
                frame,
                (int(x), int(y - ry * 0.35)),
                (int(rx * 0.75), max(1, int(ry * 0.35))),
                0, 200, 340, (92, 94, 98), 1, cv2.LINE_AA,
            )

        if pothole["crack"] > 0.5 and rx > 4:
            crack = np.array(
                [
                    [x - rx * 1.3, y + ry * 0.3],
                    [x - rx * 0.6, y + ry * 0.1],
                    [x - rx * 0.2, y - ry * 0.2],
                ],
                dtype=np.int32,
            )
            cv2.polylines(frame, [crack], False, (48, 50, 54), 1, cv2.LINE_AA)
''')

# ---------------------------------------------------------------- gps.py
_load("gps", r'''"""Position sources: a scripted demo route, dead reckoning, or a serial GPS.

The demo route is a loop of real Bengaluru streets.  It gives the pipeline a
believable latitude/longitude and heading without needing a GPS fix, so the
hazard map, the "ahead" list and the exported data all look like a real drive.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from .geo import bearing, destination, haversine

# A ~4.3 km loop around MG Road / Trinity / Richmond Circle, Bengaluru.
DEMO_ROUTE: list[tuple[float, float]] = [
    (12.97560, 77.60680),   # MG Road, Trinity Circle
    (12.97635, 77.60940),
    (12.97705, 77.61210),
    (12.97785, 77.61520),
    (12.97880, 77.61830),
    (12.97955, 77.62130),
    (12.97840, 77.62340),
    (12.97620, 77.62430),
    (12.97380, 77.62390),
    (12.97150, 77.62270),
    (12.96940, 77.62080),
    (12.96770, 77.61840),
    (12.96620, 77.61570),
    (12.96490, 77.61280),
    (12.96405, 77.60970),
    (12.96420, 77.60660),
    (12.96530, 77.60390),
    (12.96710, 77.60190),
    (12.96930, 77.60080),
    (12.97170, 77.60100),
    (12.97380, 77.60220),
    (12.97520, 77.60430),
    (12.97560, 77.60680),
]


@dataclass
class Pose:
    lat: float
    lng: float
    heading: float
    speed_kmh: float
    ok: bool = True
    source: str = "demo"
    accuracy_m: float = 4.0


class DemoRoute:
    """Walks a polyline at a fixed speed and reports a pose."""

    def __init__(self, points: list[tuple[float, float]] | None = None,
                 speed_kmh: float = 32.0) -> None:
        pts = list(points or DEMO_ROUTE)
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        self.points = pts
        self.speed_kmh = max(1.0, float(speed_kmh))
        self.segments: list[float] = []
        for a, b in zip(pts, pts[1:]):
            self.segments.append(haversine(a[0], a[1], b[0], b[1]))
        self.length = sum(self.segments)
        self.along = 0.0
        self.laps = 0
        self._headings = [
            bearing(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])
        ]

    def advance(self, metres: float) -> None:
        self.along += max(0.0, float(metres))
        while self.length > 0 and self.along >= self.length:
            self.along -= self.length
            self.laps += 1

    def pose(self, speed_kmh: float | None = None) -> Pose:
        if not self.segments or self.length <= 0:
            lat, lng = self.points[0]
            return Pose(lat, lng, 0.0, self.speed_kmh)
        remain = self.along
        idx = 0
        for i, length in enumerate(self.segments):
            if remain <= length or i == len(self.segments) - 1:
                idx = i
                break
            remain -= length
        a = self.points[idx]
        b = self.points[idx + 1]
        seg = max(1e-6, self.segments[idx])
        t = max(0.0, min(1.0, remain / seg))
        lat = a[0] + (b[0] - a[0]) * t
        lng = a[1] + (b[1] - a[1]) * t
        # blend headings at corners so the arrow does not snap
        h = self._headings[idx]
        if t > 0.82 and idx + 1 < len(self._headings):
            nxt = self._headings[idx + 1]
            w = (t - 0.82) / 0.18 * 0.5
            diff = (nxt - h + 540.0) % 360.0 - 180.0
            h = (h + diff * w + 360.0) % 360.0
        speed = self.speed_kmh if speed_kmh is None else speed_kmh
        return Pose(lat, lng, h, speed, True, "demo", 4.0)


class DeadReckoner:
    """Integrates speed+heading from a known origin (used when GPS is absent)."""

    def __init__(self, lat: float, lng: float, heading: float = 90.0) -> None:
        self.lat = float(lat)
        self.lng = float(lng)
        self.heading = float(heading) % 360.0
        self.odometer = 0.0

    def advance(self, metres: float, heading: float | None = None) -> Pose:
        if heading is not None:
            self.heading = float(heading) % 360.0
        self.odometer += max(0.0, metres)
        self.lat, self.lng = destination(self.lat, self.lng, self.heading, metres)
        return Pose(self.lat, self.lng, self.heading, 0.0, True, "dead-reckoning", 25.0)


class NmeaGps:
    """Minimal NMEA reader for USB/serial GPS dongles (GPRMC + GPGGA)."""

    def __init__(self, port: str, baud: int = 9600) -> None:
        self.port = port
        self.baud = int(baud)
        self.pose = Pose(0.0, 0.0, 0.0, 0.0, False, "gps", 99.0)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error = ""

    def start(self) -> bool:
        try:
            import serial  # pyserial
        except ImportError:
            self.error = "pyserial is not installed"
            return False
        try:
            self._serial = serial.Serial(self.port, self.baud, timeout=1.0)
        except Exception as exc:  # serial.SerialException and friends
            self.error = str(exc)
            return False
        self._thread = threading.Thread(target=self._loop, name="nmea", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        try:
            self._serial.close()
        except Exception:
            pass

    def current(self) -> Pose:
        with self._lock:
            return Pose(self.pose.lat, self.pose.lng, self.pose.heading,
                        self.pose.speed_kmh, self.pose.ok, "gps", self.pose.accuracy_m)

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                raw = self._serial.readline().decode("ascii", "ignore").strip()
            except Exception as exc:
                self.error = str(exc)
                time.sleep(0.5)
                continue
            if raw.startswith("$GPRMC") or raw.startswith("$GNRMC"):
                self._parse_rmc(raw)
            elif raw.startswith("$GPGGA") or raw.startswith("$GNGGA"):
                self._parse_gga(raw)

    def _parse_rmc(self, line: str) -> None:
        f = line.split(",")
        if len(f) < 10 or f[2] != "A":
            return
        lat = _nmea_deg(f[3], f[4])
        lng = _nmea_deg(f[5], f[6])
        speed = float(f[7] or 0.0) * 1.852
        try:
            heading = float(f[8] or 0.0)
        except ValueError:
            heading = self.pose.heading
        with self._lock:
            self.pose = Pose(lat, lng, heading, speed, True, "gps", 5.0)

    def _parse_gga(self, line: str) -> None:
        f = line.split(",")
        if len(f) < 10 or not f[2] or not f[4]:
            return
        lat = _nmea_deg(f[2], f[3])
        lng = _nmea_deg(f[4], f[5])
        try:
            sats = int(f[7] or 0)
            hdop = float(f[8] or 9.9)
        except ValueError:
            sats, hdop = 0, 9.9
        if sats <= 0:
            return
        with self._lock:
            self.pose = Pose(lat, lng, self.pose.heading, self.pose.speed_kmh,
                             True, "gps", max(3.0, hdop * 3.0))


def _nmea_deg(value: str, hemi: str) -> float:
    if not value:
        return 0.0
    try:
        v = float(value)
    except ValueError:
        return 0.0
    deg = math.floor(v / 100.0)
    minutes = v - deg * 100.0
    out = deg + minutes / 60.0
    if hemi in ("S", "W"):
        out = -out
    return out
''')

# ---------------------------------------------------------------- store.py
_load("store", r'''"""SQLite-backed hazard store.

Every confirmed detection is projected from the camera into a world position
and stored here.  Nearby hits of the same kind are merged into one record so a
pothole that is seen for two seconds does not become sixty rows.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sqlite3
import time

from .geo import haversine

SCHEMA = """
CREATE TABLE IF NOT EXISTS hazards (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT    NOT NULL,
    lat        REAL    NOT NULL,
    lng        REAL    NOT NULL,
    severity   TEXT    NOT NULL,
    confidence REAL    NOT NULL,
    source     TEXT    NOT NULL,
    ts         REAL    NOT NULL,
    hits       INTEGER NOT NULL DEFAULT 1,
    note       TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_hazards_pos ON hazards(lat, lng);
"""

SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


class Store:
    def __init__(self, path: str = "data/roadpulse.db", dedupe_m: float = 14.0) -> None:
        self.path = path
        self.dedupe_m = float(dedupe_m)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------------
    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def add(
        self,
        kind: str,
        lat: float,
        lng: float,
        severity: str = "medium",
        confidence: float = 0.7,
        source: str = "camera",
        note: str = "",
        ts: float | None = None,
    ) -> tuple[int, bool]:
        """Insert or merge.  Returns (id, is_new)."""
        now = time.time() if ts is None else float(ts)
        near = self._nearest(lat, lng, self.dedupe_m)
        if near is not None and near["kind"] == kind:
            rank = max(SEVERITY_RANK.get(near["severity"], 1), SEVERITY_RANK.get(severity, 1))
            new_sev = next((k for k, v in SEVERITY_RANK.items() if v == rank), severity)
            self.conn.execute(
                "UPDATE hazards SET hits = hits + 1, confidence = MAX(confidence, ?),"
                " severity = ?, ts = ? WHERE id = ?",
                (float(confidence), new_sev, now, near["id"]),
            )
            self.conn.commit()
            return int(near["id"]), False

        cur = self.conn.execute(
            "INSERT INTO hazards (kind, lat, lng, severity, confidence, source, ts, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, float(lat), float(lng), severity, float(confidence), source, now, note),
        )
        self.conn.commit()
        return int(cur.lastrowid), True

    def _nearest(self, lat: float, lng: float, radius: float) -> sqlite3.Row | None:
        # cheap bounding box first, then exact distance
        dlat = radius / 111320.0
        dlng = radius / max(1.0, 111320.0 * abs(math.cos(math.radians(lat))))
        rows = self.conn.execute(
            "SELECT * FROM hazards WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
            (lat - dlat, lat + dlat, lng - dlng, lng + dlng),
        ).fetchall()
        best = None
        best_d = radius
        for row in rows:
            d = haversine(lat, lng, row["lat"], row["lng"])
            if d <= best_d:
                best_d, best = d, row
        return best

    # ------------------------------------------------------------------
    def all(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM hazards ORDER BY ts DESC").fetchall()

    def get(self, hazard_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM hazards WHERE id = ?", (hazard_id,)).fetchone()

    def remove(self, hazard_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM hazards WHERE id = ?", (hazard_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def clear(self, source: str = "") -> int:
        if source:
            cur = self.conn.execute("DELETE FROM hazards WHERE source = ?", (source,))
        else:
            cur = self.conn.execute("DELETE FROM hazards")
        self.conn.commit()
        return cur.rowcount

    def nearby(self, lat: float, lng: float, radius: float = 120.0) -> list[dict]:
        out = []
        for row in self.all():
            d = haversine(lat, lng, row["lat"], row["lng"])
            if d <= radius:
                item = dict(row)
                item["distance_m"] = d
                out.append(item)
        out.sort(key=lambda h: h["distance_m"])
        return out

    def ahead(self, lat: float, lng: float, heading: float, radius: float = 60.0,
              cone: float = 75.0) -> list[dict]:
        """Hazards roughly in front of the vehicle, nearest first."""
        from .geo import angle_diff, bearing

        out = []
        for row in self.all():
            d = haversine(lat, lng, row["lat"], row["lng"])
            if d > radius or d < 0.8:
                continue
            brg = bearing(lat, lng, row["lat"], row["lng"])
            off = abs(angle_diff(brg, heading))
            if off > cone or (d > 12.0 and off > cone * 0.75):
                continue
            item = dict(row)
            item["distance_m"] = d
            item["offset_deg"] = angle_diff(brg, heading)
            out.append(item)
        out.sort(key=lambda h: h["distance_m"])
        return out

    # ------------------------------------------------------------------
    def stats(self) -> dict:
        rows = self.conn.execute(
            "SELECT kind, severity, COUNT(*) AS n FROM hazards GROUP BY kind, severity"
        ).fetchall()
        counts = {"pothole": 0, "hump": 0}
        sev = {"low": 0, "medium": 0, "high": 0}
        for row in rows:
            counts[row["kind"]] = counts.get(row["kind"], 0) + row["n"]
            sev[row["severity"]] = sev.get(row["severity"], 0) + row["n"]
        total = sum(counts.values())
        return {"total": total, "potholes": counts.get("pothole", 0),
                "humps": counts.get("hump", 0), "severity": sev}

    def export(self, out_dir: str = "exports", stamp: str | None = None) -> tuple[str, str]:
        os.makedirs(out_dir, exist_ok=True)
        stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
        csv_path = os.path.join(out_dir, f"hazards_{stamp}.csv")
        json_path = os.path.join(out_dir, f"hazards_{stamp}.json")
        rows = [dict(r) for r in self.all()]

        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh, fieldnames=["id", "kind", "lat", "lng", "severity", "confidence",
                                "source", "ts", "hits", "note"]
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump({"exported": time.time(), "count": len(rows), "hazards": rows}, fh, indent=2)
        return csv_path, json_path
''')

# ---------------------------------------------------------------- pipeline.py
_load("pipeline", r'''"""The detection pipeline shared by the desktop UI and headless mode.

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
''')

# ---------------------------------------------------------------- assistant.py
_load("assistant", r'''"""Saarthi - the in-app driving assistant.

The browser version talks to an LLM when one is configured.  This Python build
is deliberately offline: intents are matched with a few regular expressions and
answered from the live pipeline state, so the assistant always works, even with
no network and no API key.
"""
from __future__ import annotations

import re
import time

HELP = (
    "Try: status, what's ahead, how many potholes, export, snapshot, "
    "clear, mute, units imperial, sensitivity 1.4, pause, speed 40, help"
)


def _fmt_m(value: float, units: str = "metric") -> str:
    if units == "imperial":
        feet = value * 3.28084
        if feet < 1000:
            return f"{feet:.0f} ft"
        return f"{value / 1609.344:.1f} mi"
    if value < 1000:
        return f"{value:.0f} m"
    return f"{value / 1000:.1f} km"


class Assistant:
    def __init__(self, app, units: str = "metric") -> None:
        self.app = app
        self.units = units
        self.pending_clear = 0.0
        self.last_reply = "Saarthi ready. Ask me what's ahead."
        self.history: list[tuple[str, str]] = []

    # ------------------------------------------------------------------
    def handle(self, text: str) -> str:
        cmd = (text or "").strip()
        if not cmd:
            return self.last_reply
        low = cmd.lower()
        reply = self._route(low, cmd)
        self.last_reply = reply
        self.history.append((cmd, reply))
        if len(self.history) > 40:
            self.history.pop(0)
        return reply

    def announce(self, text: str) -> str:
        """Pipeline-driven line (a hazard is coming up)."""
        self.last_reply = text
        return text

    # ------------------------------------------------------------------
    def _route(self, low: str, raw: str) -> str:
        app = self.app
        pipe = getattr(app, "pipeline", None)
        units = getattr(pipe, "units", self.units) if pipe else self.units

        if re.search(r"\b(help|commands|what can you do)\b", low):
            return HELP

        if re.search(r"\b(status|how are we|summary|report)\b", low):
            return self._status()

        if re.search(r"\b(ahead|coming up|next hazard|nearest|danger)\b", low):
            return self._ahead()

        if re.search(r"\bhow many\b|\bcount\b|\btotal\b", low):
            return self._counts()

        if re.fullmatch(r"(hi|hello|hey|namaste)[!. ]*", low):
            return "Saarthi here. Watching the road with you. Ask 'status' or 'what's ahead'."

        if re.search(r"\b(mute|silence|quiet)\b", low) and "unmute" not in low:
            app.set_mute(True)
            return "Alerts muted. Say 'unmute' to bring the beeps back."

        if re.search(r"\bunmute\b|\bsound on\b", low):
            app.set_mute(False)
            return "Alerts unmuted."

        if re.search(r"\b(export|save data|csv)\b", low):
            try:
                csv_path, json_path = app.export()
                return f"Exported {self._counts_value()} hazards to {csv_path} and {json_path}."
            except Exception as exc:
                return f"Export failed: {exc}"

        if re.search(r"\bsnapshot|screenshot|capture\b", low):
            try:
                path = app.snapshot()
                return f"Saved the current view to {path}."
            except Exception as exc:
                return f"Snapshot failed: {exc}"

        if re.search(r"\bclear\b|\bdelete all\b|\breset log\b", low):
            if "cancel" in low or "no" == low:
                self.pending_clear = 0.0
                return "Clear cancelled."
            if self.pending_clear and time.time() - self.pending_clear < 20.0:
                self.pending_clear = 0.0
                n = app.clear_hazards()
                return f"Cleared {n} hazards from the log."
            self.pending_clear = time.time()
            return "That deletes every logged hazard. Say 'clear' again within 20 seconds to confirm."

        if re.search(r"\b(pause|hold|stop)\b", low):
            app.set_paused(True)
            return "Paused. Say 'resume' or press space."

        if re.search(r"\bresume|unpause|carry on|continue\b", low):
            app.set_paused(False)
            return "Back on the road."

        if re.search(r"\bmetric\b", low):
            app.set_units("metric")
            return "Using metres and km/h."

        if re.search(r"\b(imperial|miles|feet|mph)\b", low):
            app.set_units("imperial")
            return "Using feet, miles and mph."

        m = re.search(r"sensitivity\s*(?:to|=|at)?\s*([0-9]+(?:\.[0-9]+)?)", low)
        if m:
            value = max(0.4, min(2.5, float(m.group(1))))
            app.set_sensitivity(value)
            return f"Detection sensitivity set to {value:.2f}."

        if re.search(r"\b(more sensitive|increase sensitivity|louder)\b", low):
            return self._nudge(0.15)
        if re.search(r"\b(less sensitive|decrease sensitivity|quieter)\b", low):
            return self._nudge(-0.15)

        m = re.search(r"speed\s*(?:to|=|at)?\s*([0-9]+)", low)
        if m:
            value = max(5, min(120, int(m.group(1))))
            app.set_speed(value)
            return f"Driving speed set to {value} km/h."

        if re.search(r"\b(explain|how does|how do you|detect)\b", low):
            return (
                "I look for dark blobs on the road that are darker than their surroundings, "
                "roughly horizontal, and smaller than a black-hat kernel. Candidates must "
                "survive several frames and pass a contrast check before they are logged."
            )

        if re.search(r"\b(where|location|gps)\b", low):
            pose = getattr(pipe, "pose", None)
            if pose is None:
                return "I have no position fix right now."
            return (
                f"Position {pose.lat:.5f}, {pose.lng:.5f}, heading {pose.heading:.0f} degrees, "
                f"{pose.source}, accuracy about {pose.accuracy_m:.0f} m."
            )

        if re.search(r"\b(thanks|thank you|good job)\b", low):
            return "Anytime. Keep your eyes up and I'll watch the asphalt."

        return f"I didn't catch that. {HELP}"

    # ------------------------------------------------------------------
    def _nudge(self, delta: float) -> str:
        app = self.app
        pipe = getattr(app, "pipeline", None)
        current = getattr(pipe, "sensitivity", 1.0) if pipe else 1.0
        value = max(0.4, min(2.5, round(current + delta, 2)))
        app.set_sensitivity(value)
        return f"Sensitivity now {value:.2f}."

    def _counts_value(self) -> int:
        pipe = getattr(self.app, "pipeline", None)
        return int(pipe.store.stats()["total"]) if pipe else 0

    def _counts(self) -> str:
        pipe = getattr(self.app, "pipeline", None)
        if pipe is None:
            return "The detector is not running yet."
        stats = pipe.store.stats()
        if stats["total"] == 0:
            return "Nothing logged yet. The road has been clean so far."
        sev = stats["severity"]
        return (
            f"{stats['total']} hazards logged: {stats['potholes']} potholes and "
            f"{stats['humps']} humps. Severity: {sev['high']} high, "
            f"{sev['medium']} medium, {sev['low']} low."
        )

    def _ahead(self) -> str:
        pipe = getattr(self.app, "pipeline", None)
        if pipe is None:
            return "The detector is not running yet."
        pose = getattr(pipe, "pose", None)
        if pose is None:
            return "I have no position fix right now."
        ahead = pipe.store.ahead(pose.lat, pose.lng, pose.heading, radius=60.0)
        pipe.ahead = ahead
        if not ahead:
            return "Nothing in the next 60 metres. Road looks clear."
        h = ahead[0]
        units = getattr(pipe, "units", "metric")
        extra = ""
        if len(ahead) > 1:
            extra = f" Then {len(ahead) - 1} more within 60 m."
        return (
            f"{h['kind'].title()} ahead in {_fmt_m(h['distance_m'], units)}, "
            f"{h['severity']} severity, {h['confidence'] * 100:.0f} percent confident.{extra}"
        )

    def _status(self) -> str:
        pipe = getattr(self.app, "pipeline", None)
        if pipe is None:
            return "The detector is not running yet."
        pose = pipe.pose
        units = getattr(pipe, "units", "metric")
        stats = pipe.store.stats()
        speed = pose.speed_kmh
        if units == "imperial":
            speed_txt = f"{speed * 0.621371:.0f} mph"
        else:
            speed_txt = f"{speed:.0f} km/h"
        return (
            f"Driving at {speed_txt}, {_fmt_m(pipe.trip_m, units)} covered this session. "
            f"{stats['total']} hazards logged, {pipe.fps:.0f} fps, "
            f"source {pipe.source_name}. {self._ahead()}"
        )
''')

# ---------------------------------------------------------------- audio.py
_load("audio", r'''"""Audible feedback: alert beeps, and optional speech if pyttsx3 is present."""
from __future__ import annotations

import queue
import threading

try:  # Windows
    import winsound
except ImportError:  # pragma: no cover - other platforms
    winsound = None

try:  # optional, pip install pyttsx3
    import pyttsx3
except Exception:  # pragma: no cover - optional dependency
    pyttsx3 = None


TONE = {
    "high": [(1050, 90), (1050, 90), (1050, 140)],
    "medium": [(880, 90), (880, 110)],
    "low": [(660, 110)],
}


class Announcer:
    """Non-blocking beeps and speech.

    The pipeline must never wait for audio, so every sound is pushed onto a
    worker thread.  If winsound is unavailable the class quietly does nothing.
    """

    def __init__(self, mute: bool = False, speech: bool = False) -> None:
        self.mute = bool(mute)
        self.speech = bool(speech and pyttsx3 is not None)
        self._queue: queue.Queue = queue.Queue(maxsize=32)
        self._stop = threading.Event()
        self._engine = None
        self._worker = threading.Thread(target=self._loop, name="audio", daemon=True)
        self._worker.start()
        if self.speech:
            try:
                self._engine = pyttsx3.init()
                self._engine.setProperty("rate", 178)
            except Exception:
                self._engine = None
                self.speech = False

    # ------------------------------------------------------------------
    def alert(self, severity: str) -> None:
        if self.mute:
            return
        for freq, ms in TONE.get(severity, TONE["medium"]):
            self._put(("beep", freq, ms))

    def say(self, text: str) -> None:
        if self.mute or not text:
            return
        if self.speech:
            self._put(("say", text))

    def close(self) -> None:
        self._stop.set()
        self._put(None)

    # ------------------------------------------------------------------
    def _put(self, item) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.4)
            except queue.Empty:
                continue
            if item is None:
                break
            try:
                if item[0] == "beep":
                    if winsound is not None:
                        winsound.Beep(int(item[1]), int(item[2]))
                elif item[0] == "say" and self._engine is not None:
                    self._engine.say(item[1])
                    self._engine.runAndWait()
            except Exception:
                pass


def available() -> dict:
    return {"winsound": winsound is not None, "speech": pyttsx3 is not None}
''')

# ---------------------------------------------------------------- render.py
_load("render", r'''"""Composited cockpit image: dashcam, hazard list, radar and status strip.

Everything is drawn with OpenCV so the exact same renderer serves the desktop
window, snapshots, and headless video output.
"""
from __future__ import annotations

import math
import time

import cv2
import numpy as np

from .detector import draw_detections
from .geo import haversine

W, H = 1120, 688

BG = (24, 20, 16)
PANEL = (34, 29, 24)
PANEL_2 = (43, 37, 31)
LINE = (62, 55, 47)
TEXT = (235, 235, 231)
MUTED = (152, 150, 144)
DIM = (108, 106, 100)
ACCENT = (255, 196, 92)          # BGR: teal/cyan
RED = (96, 96, 240)
AMBER = (72, 190, 245)
GREEN = (140, 215, 120)
CYAN = (231, 188, 92)

SEV_COLOUR = {"high": RED, "medium": AMBER, "low": GREEN}

FONT = cv2.FONT_HERSHEY_DUPLEX
FONT_S = cv2.FONT_HERSHEY_SIMPLEX

CAM_X, CAM_Y, CAM_W, CAM_H = 16, 64, 640, 360
STAT_Y = 432
SAARTHI_Y = 516
RIGHT_X, RIGHT_W = 676, 428
AHEAD_Y, AHEAD_H = 64, 240
RADAR_Y, RADAR_H = 312, 352


def _text(img, s, org, scale=0.46, colour=TEXT, thick=1, font=FONT_S, shadow=True):
    if shadow:
        cv2.putText(img, s, (org[0] + 1, org[1] + 1), font, scale, (8, 8, 8), thick + 1, cv2.LINE_AA)
    cv2.putText(img, s, org, font, scale, colour, thick, cv2.LINE_AA)


def _panel(img, x, y, w, h, colour=PANEL, radius=10):
    overlay = img.copy()
    cv2.rectangle(overlay, (x, y), (x + w, y + h), colour, -1, cv2.LINE_AA)
    mask = np.zeros((H, W), np.uint8)
    cv2.rectangle(mask, (x, y), (x + w, y + h), 255, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 9)
    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    img[:] = (overlay.astype(np.float32) * alpha + img.astype(np.float32) * (1 - alpha)).astype(np.uint8)


def _wrap(text: str, max_px: int, scale: float, font=FONT_S, thick=1) -> list[str]:
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        trial = (line + " " + word).strip()
        (tw, _), _ = cv2.getTextSize(trial, font, scale, thick)
        if tw <= max_px or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fmt(value: float, units: str = "metric") -> str:
    if units == "imperial":
        feet = value * 3.28084
        if feet < 1000:
            return f"{feet:.0f} ft"
        return f"{value / 1609.344:.1f} mi"
    if value < 1000:
        return f"{value:.0f} m"
    return f"{value / 1000:.1f} km"


class Renderer:
    def __init__(self, units: str = "metric") -> None:
        self.units = units
        self._base = self._build_base()

    def set_units(self, units: str) -> None:
        self.units = units

    # ------------------------------------------------------------------
    def _build_base(self) -> np.ndarray:
        img = np.zeros((H, W, 3), np.uint8)
        img[:] = BG

        # header
        cv2.rectangle(img, (0, 0), (W, 54), (29, 24, 20), -1)
        cv2.line(img, (0, 54), (W, 54), LINE, 1)
        _text(img, "ROADPULSE", (18, 34), 0.72, ACCENT, 2, FONT)
        _text(img, "CV", (196, 34), 0.72, TEXT, 2, FONT)
        _text(img, "pothole + hump detection  /  Saarthi onboard", (240, 34), 0.40, MUTED, 1, FONT_S)

        _panel(img, CAM_X, CAM_Y, CAM_W, CAM_H, (12, 12, 12), 6)
        _panel(img, RIGHT_X, AHEAD_Y, RIGHT_W, AHEAD_H)
        _panel(img, RIGHT_X, RADAR_Y, RIGHT_W, RADAR_H)

        _text(img, "AHEAD", (RIGHT_X + 18, AHEAD_Y + 30), 0.50, ACCENT, 1, FONT)
        _text(img, "RADAR", (RIGHT_X + 18, RADAR_Y + 30), 0.50, ACCENT, 1, FONT)
        _text(img, "100 m", (RIGHT_X + RIGHT_W - 66, RADAR_Y + 30), 0.38, DIM, 1, FONT_S)

        # stats strip
        _panel(img, CAM_X, STAT_Y, CAM_W, 76, PANEL)
        for i, (label, cx) in enumerate(
            (("SPEED", 0), ("TRIP", 1), ("POTHOLES", 2), ("HUMPS", 3), ("SOURCE", 4))
        ):
            x = CAM_X + 14 + i * 125
            if i:
                cv2.line(img, (x - 12, STAT_Y + 12), (x - 12, STAT_Y + 64), LINE, 1)
            _text(img, label, (x, STAT_Y + 22), 0.34, DIM, 1, FONT_S)

        # Saarthi strip
        _panel(img, CAM_X, SAARTHI_Y, CAM_W, 96, PANEL)
        _text(img, "SAARTHI", (CAM_X + 16, SAARTHI_Y + 26), 0.40, ACCENT, 1, FONT)
        cv2.circle(img, (CAM_X + 104, SAARTHI_Y + 20), 4, ACCENT, -1, cv2.LINE_AA)
        cv2.circle(img, (CAM_X + 104, SAARTHI_Y + 20), 8, ACCENT, 1, cv2.LINE_AA)

        # footer / keys
        _text(
            img,
            "SPACE pause   D demo   C clear   E export   S snapshot   M mute   +/- sensitivity   Q quit",
            (18, H - 12),
            0.38,
            DIM,
            1,
            FONT_S,
        )
        _text(img, "type a command below and press Enter", (W - 330, H - 12), 0.38, DIM, 1, FONT_S)
        return img

    # ------------------------------------------------------------------
    def compose(
        self,
        info,
        stats: dict,
        reply: str,
        muted: bool = False,
        paused: bool = False,
        route_pts: list | None = None,
        alert_flash: float = 0.0,
    ) -> np.ndarray:
        img = self._base.copy()
        self._draw_header(img, info, paused)
        self._draw_cam(img, info)
        self._draw_stats(img, info, stats)
        self._draw_saarthi(img, reply, muted)
        self._draw_ahead(img, info)
        self._draw_radar(img, info, route_pts or [], alert_flash)
        return img

    # ------------------------------------------------------------------
    def _draw_header(self, img, info, paused: bool) -> None:
        source = (info.pose.source if info.pose else "idle").upper()
        label = {"DEMO": "DEMO DRIVE", "GPS": "LIVE GPS", "DEAD-RECKONING": "LIVE / DR"}.get(source, source)
        x = W - 300
        _text(img, label, (x, 34), 0.42, ACCENT, 1, FONT_S)
        _text(img, f"{info.fps:4.1f} fps", (x + 112, 34), 0.42, MUTED, 1, FONT_S)
        _text(img, time.strftime("%H:%M:%S"), (x + 200, 34), 0.42, MUTED, 1, FONT_S)
        if paused:
            _text(img, "PAUSED", (W - 94, 34), 0.42, AMBER, 1, FONT_S)

    def _draw_cam(self, img, info) -> None:
        frame = info.frame
        if frame is None:
            _text(img, "NO SIGNAL", (CAM_X + 240, CAM_Y + 180), 0.9, DIM, 2, FONT)
            return
        h, w = frame.shape[:2]
        scale = min(CAM_W / float(w), CAM_H / float(h))
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        small = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        canvas = np.zeros((CAM_H, CAM_W, 3), np.uint8)
        ox, oy = (CAM_W - nw) // 2, (CAM_H - nh) // 2
        canvas[oy:oy + nh, ox:ox + nw] = small

        # boxes are in full-frame coordinates: scale them too
        dets = []
        for det in info.detections:
            x, y, bw, bh = det.bbox
            copy = det.__class__(**{**det.__dict__})
            copy.bbox = (int(x * scale) + ox, int(y * scale) + oy,
                         max(1, int(bw * scale)), max(1, int(bh * scale)))
            dets.append(copy)
        draw_detections(canvas, dets)

        if info.alert is not None:
            self._draw_banner(canvas, info.alert)
        else:
            cv2.rectangle(canvas, (0, 0), (CAM_W, 38), (18, 18, 18), -1)
            cv2.circle(canvas, (16, 19), 5, GREEN, -1, cv2.LINE_AA)
            _text(canvas, "ROAD CLEAR - NEXT 60 m", (30, 25), 0.44, GREEN, 1, FONT_S)

        # live badge
        cv2.circle(canvas, (CAM_W - 20, CAM_H - 20), 5, RED, -1, cv2.LINE_AA)
        _text(canvas, "REC", (CAM_W - 70, CAM_H - 14), 0.36, (210, 210, 210), 1, FONT_S)
        if info.detections:
            _text(canvas, f"{len(info.detections)} tracked", (16, CAM_H - 14),
                  0.38, (210, 210, 210), 1, FONT_S)
        else:
            _text(canvas, "scanning road", (16, CAM_H - 14),
                  0.38, (170, 170, 170), 1, FONT_S)

        img[CAM_Y:CAM_Y + CAM_H, CAM_X:CAM_X + CAM_W] = canvas

    def _draw_banner(self, canvas, alert: dict) -> None:
        colour = SEV_COLOUR.get(alert["severity"], AMBER)
        cv2.rectangle(canvas, (0, 0), (CAM_W, 46), (26, 22, 20), -1)
        cv2.rectangle(canvas, (0, 0), (6, 46), colour, -1)
        kind = "HUMP" if alert["kind"] == "hump" else "POTHOLE"
        dist = _fmt(alert["distance_m"], self.units)
        _text(canvas, kind, (20, 32), 0.62, colour, 1, FONT)
        _text(canvas, "AHEAD", (128, 32), 0.44, MUTED, 1, FONT_S)
        _text(canvas, dist, (250, 33), 0.70, TEXT, 2, FONT)
        _text(canvas, alert["severity"].upper(), (CAM_W - 96, 32), 0.48, colour, 1, FONT)

    def _draw_stats(self, img, info, stats: dict) -> None:
        units = self.units
        speed = info.pose.speed_kmh if info.pose else 0.0
        if units == "imperial":
            speed_txt = f"{speed * 0.621371:.0f}"
            unit_txt = "mph"
        else:
            speed_txt = f"{speed:.0f}"
            unit_txt = "km/h"
        _text(img, speed_txt, (CAM_X + 14, STAT_Y + 58), 0.82, TEXT, 2, FONT)
        (tw, _), _ = cv2.getTextSize(speed_txt, FONT, 0.82, 2)
        _text(img, unit_txt, (CAM_X + 20 + tw, STAT_Y + 58), 0.34, MUTED, 1, FONT_S)

        _text(img, _fmt(info.trip_m, units), (CAM_X + 124 + 14, STAT_Y + 56), 0.62, TEXT, 1, FONT)
        _text(img, str(stats.get("potholes", 0)), (CAM_X + 264, STAT_Y + 56), 0.82, ACCENT, 2, FONT)
        _text(img, str(stats.get("humps", 0)), (CAM_X + 389, STAT_Y + 56), 0.82, CYAN, 2, FONT)
        source = (info.pose.source if info.pose else "-").upper()
        _text(img, source, (CAM_X + 514, STAT_Y + 54), 0.40, MUTED, 1, FONT_S)

    def _draw_saarthi(self, img, reply: str, muted: bool) -> None:
        colour = MUTED if muted else TEXT
        x = CAM_X + 16
        y = SAARTHI_Y + 48
        lines = _wrap(reply, CAM_W - 34, 0.44)
        for line in lines[:3]:
            _text(img, line, (x, y), 0.44, colour, 1, FONT_S)
            y += 20
        if muted:
            _text(img, "MUTED", (CAM_X + CAM_W - 66, SAARTHI_Y + 26), 0.38, AMBER, 1, FONT_S)

    def _draw_ahead(self, img, info) -> None:
        rows = info.ahead[:4]
        if not rows:
            _text(img, "No hazards within 60 m", (RIGHT_X + 20, AHEAD_Y + 78), 0.44, GREEN, 1, FONT_S)
            _text(img, "scanning the road surface", (RIGHT_X + 20, AHEAD_Y + 104), 0.38, DIM, 1, FONT_S)
            return
        for i, h in enumerate(rows):
            y = AHEAD_Y + 52 + i * 46
            colour = SEV_COLOUR.get(h["severity"], AMBER)
            cv2.rectangle(img, (RIGHT_X + 14, y), (RIGHT_X + 18, y + 32), colour, -1)
            kind = "Hump" if h["kind"] == "hump" else "Pothole"
            _text(img, kind, (RIGHT_X + 28, y + 16), 0.46, TEXT, 1, FONT_S)
            _text(img, h["severity"], (RIGHT_X + 112, y + 16), 0.34, colour, 1, FONT_S)
            _text(img, _fmt(h["distance_m"], self.units), (RIGHT_X + 194, y + 16), 0.44, TEXT, 1, FONT_S)
            _text(img, f"#{h['id']}", (RIGHT_X + 292, y + 16), 0.36, DIM, 1, FONT_S)
            hits = int(h.get("hits", 1))
            _text(
                img,
                f"{h['confidence'] * 100:.0f}% confident" + (f"  /  seen {hits}x" if hits > 1 else ""),
                (RIGHT_X + 28, y + 31),
                0.31,
                DIM,
                1,
                FONT_S,
            )

    def _draw_radar(self, img, info, route_pts: list, alert_flash: float) -> None:
        cx = RIGHT_X + RIGHT_W // 2
        cy = RADAR_Y + 194
        radius = 132
        per_m = radius / 100.0

        # rings
        for metres in (25, 50, 75, 100):
            r = int(metres * per_m)
            shade = (52, 46, 40) if metres < 100 else (62, 55, 47)
            cv2.circle(img, (cx, cy), r, shade, 1, cv2.LINE_AA)
            _text(img, str(metres), (cx + 4, cy - r + 12), 0.26, (86, 82, 76), 1, FONT_S, shadow=False)

        # cross-hairs
        cv2.line(img, (cx - radius, cy), (cx + radius, cy), (44, 40, 35), 1, cv2.LINE_AA)
        cv2.line(img, (cx, cy - radius), (cx, cy + radius), (44, 40, 35), 1, cv2.LINE_AA)

        pose = info.pose
        if pose is None:
            return
        heading = math.radians(pose.heading)

        def project(lat: float, lng: float) -> tuple[int, int] | None:
            dy = (lat - pose.lat) * 111320.0
            dx = (lng - pose.lng) * 111320.0 * math.cos(math.radians(pose.lat))
            fwd = dx * math.sin(heading) + dy * math.cos(heading)
            right = dx * math.cos(heading) - dy * math.sin(heading)
            if abs(fwd) > 140 or abs(right) > 140:
                return None
            return int(cx + right * per_m), int(cy - fwd * per_m)

        # route ribbon (densified so long demo segments still draw)
        dense: list[tuple[float, float]] = []
        for a, b in zip(route_pts, route_pts[1:]):
            seg = max(1.0, haversine(a[0], a[1], b[0], b[1]))
            steps = max(1, min(40, int(seg / 6.0)))
            for k in range(steps):
                t = k / float(steps)
                dense.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        if route_pts:
            dense.append(route_pts[-1])
        pts = [project(lat, lng) for lat, lng in dense]
        pts = [p for p in pts if p is not None]
        if len(pts) > 1:
            arr = np.array(pts, np.int32)
            cv2.polylines(img, [arr], False, (62, 58, 52), 6, cv2.LINE_AA)
            cv2.polylines(img, [arr], False, (108, 100, 88), 1, cv2.LINE_AA)

        # hazards
        for h in info.ahead:
            p = project(h["lat"], h["lng"])
            if p is None:
                continue
            colour = SEV_COLOUR.get(h["severity"], AMBER)
            cv2.circle(img, p, 6, (20, 18, 16), -1, cv2.LINE_AA)
            cv2.circle(img, p, 5, colour, -1, cv2.LINE_AA)
            if h is info.alert or (info.alert and h["id"] == info.alert["id"]):
                pulse = 9 + int(3 * (0.5 + 0.5 * math.sin(alert_flash * 6.0)))
                cv2.circle(img, p, pulse, colour, 1, cv2.LINE_AA)

        # compass
        nx = int(cx - math.sin(heading) * radius)
        ny = int(cy - math.cos(heading) * radius)
        _text(img, "N", (nx - 4, ny - 6), 0.34, (120, 116, 110), 1, FONT_S, shadow=False)

        # ego
        tri = np.array(
            [[cx, cy - 12], [cx - 8, cy + 8], [cx, cy + 4], [cx + 8, cy + 8]], np.int32
        )
        cv2.fillPoly(img, [tri], (245, 245, 240), cv2.LINE_AA)
        cv2.polylines(img, [tri], True, (26, 22, 18), 1, cv2.LINE_AA)

        # forward cone
        cone = np.array([[cx, cy], [cx - 52, cy - 126], [cx + 52, cy - 126]], np.int32)
        overlay = img.copy()
        cv2.fillPoly(overlay, [cone], (48, 40, 30))
        cv2.addWeighted(overlay, 0.22, img, 0.78, 0, img)

        _text(img, f"{len(info.ahead)} within 60 m", (RIGHT_X + 18, RADAR_Y + RADAR_H - 14),
              0.34, MUTED, 1, FONT_S)
''')

# ---------------------------------------------------------------- ui.py
_load("ui", r'''"""Desktop cockpit for RoadPulse CV (Tkinter + Pillow)."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
from PIL import Image, ImageTk

from .assistant import Assistant
from .audio import Announcer
from .config import APP_NAME, Config, save_settings
from .geo import fmt_dist
from .pipeline import Pipeline
from .render import H, W, Renderer


class RoadPulseUI(tk.Tk):
    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self.cfg = cfg
        self.title(f"{APP_NAME} - pothole and hump detection")
        self.configure(bg="#171310")
        self.minsize(880, 560)

        self.pipeline = Pipeline(cfg)
        self.renderer = Renderer(cfg.units)
        self.assistant = Assistant(self, cfg.units)
        self.announcer = Announcer(mute=not cfg.beep)
        self.pipeline.on_alert = self._on_alert
        self.pipeline.on_new_hazard = self._on_new_hazard

        self.last_info = None
        self._tkimg = None
        self._empty = 0
        self._alert_flash = 0.0
        self._pending_clear = 0.0
        self._last_compose = 0.0

        self._build_widgets()
        self._bind_keys()
        self._place_window()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if cfg.autostart != "none":
            self.after(150, lambda: self.start(cfg.autostart, cfg.video))
        self.after(30, self._tick)

    def _place_window(self) -> None:
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(1180, int(sw * 0.92))
        h = min(820, int(sh * 0.92))
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2)}")

    # ------------------------------------------------------------------ ui
    def _build_widgets(self) -> None:
        bar = tk.Frame(self, bg="#1d1815", padx=8, pady=6)
        bar.pack(side=tk.TOP, fill=tk.X)

        def button(text, command, accent=False):
            b = tk.Button(
                bar, text=text, command=command, relief=tk.FLAT,
                bg="#2b241e" if not accent else "#3f6f63",
                fg="#f0ece6", activebackground="#3a312a", activeforeground="#ffffff",
                padx=10, pady=3, bd=0, cursor="hand2", font=("Segoe UI", 9),
            )
            b.pack(side=tk.LEFT, padx=2)
            return b

        button("Demo", self.start_demo, accent=True)
        button("Camera", self.start_camera)
        button("Video...", self.start_video)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=2)
        self.btn_pause = button("Pause", self.toggle_pause)
        button("Snapshot", self.snapshot)
        button("Export", self.export)
        self.btn_clear = button("Clear", self.clear_hazards)
        self.btn_mute = button("Mute", self.toggle_mute)
        button("Help", self.show_help)

        self.status_var = tk.StringVar(value="starting...")
        tk.Label(
            bar, textvariable=self.status_var, bg="#1d1815", fg="#a9a49c",
            font=("Consolas", 9), padx=10,
        ).pack(side=tk.RIGHT)

        self.label = tk.Label(self, bg="#171310", bd=0, highlightthickness=0)
        self.label.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        bottom = tk.Frame(self, bg="#1d1815", padx=8, pady=6)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)
        tk.Label(
            bottom, text="You:", bg="#1d1815", fg="#8fb9a8", font=("Segoe UI", 9)
        ).pack(side=tk.LEFT)
        self.entry = tk.Entry(
            bottom, bg="#252019", fg="#f0ece6", insertbackground="#f0ece6",
            relief=tk.FLAT, font=("Segoe UI", 10),
        )
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 6), ipady=3)
        self.entry.bind("<Return>", lambda _e: self.submit())
        tk.Button(
            bottom, text="Send", command=self.submit, relief=tk.FLAT,
            bg="#3f6f63", fg="#ffffff", activebackground="#4d8577",
            padx=12, pady=2, bd=0, cursor="hand2", font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

    def _bind_keys(self) -> None:
        self.bind_all("<Key>", self._on_key)

    def _on_key(self, event) -> None:
        if self.focus_get() is self.entry:
            return
        key = event.keysym.lower()
        if key == "space":
            self.toggle_pause()
        elif key == "d":
            self.start_demo()
        elif key == "c":
            self.clear_hazards()
        elif key == "e":
            self.export()
        elif key == "s":
            self.snapshot()
        elif key == "m":
            self.toggle_mute()
        elif key in ("plus", "equal", "kp_add"):
            self.set_sensitivity(self.pipeline.sensitivity + 0.1)
        elif key in ("minus", "kp_subtract"):
            self.set_sensitivity(self.pipeline.sensitivity - 0.1)
        elif key == "q":
            self._on_close()

    # ------------------------------------------------------------ commands
    def submit(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, tk.END)
        reply = self.assistant.handle(text)
        print(f"> {text}\n< {reply}")

    def start(self, kind: str, path: str = "") -> None:
        ok = self.pipeline.start(kind, path)
        if not ok:
            self.assistant.announce(
                f"Could not open the {kind}. Falling back to the demo drive."
            )
            ok = self.pipeline.start("demo")
        if ok:
            self.last_info = None
            self._empty = 0
            self.pipeline.set_paused(False)
            self.btn_pause.configure(text="Pause")
        name = {"demo": "demo drive", "camera": "camera", "video": "video"}.get(kind, kind)
        self.assistant.announce(f"Running the {name}. Ask 'status' or 'what's ahead'.")
        self._refresh_status()

    def start_demo(self) -> None:
        self.start("demo")

    def start_camera(self) -> None:
        self.start("camera")

    def start_video(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose a dashcam video",
            filetypes=[("Video", "*.mp4 *.avi *.mov *.mkv *.webm"), ("All files", "*.*")],
        )
        if path:
            self.pipeline.set_speed(self.cfg.speed_kmh)
            self.start("video", path)

    def toggle_pause(self) -> None:
        paused = not self.pipeline.paused
        self.pipeline.set_paused(paused)
        self.btn_pause.configure(text="Resume" if paused else "Pause")
        self.assistant.announce("Paused." if paused else "Back on the road.")

    def snapshot(self) -> str:
        img = self._compose()
        path = self.pipeline.snapshot(img)
        self.assistant.announce(f"Snapshot saved to {path}")
        print(f"snapshot: {path}")
        return path

    def export(self) -> tuple[str, str]:
        paths = self.pipeline.store.export(self.cfg.export_dir)
        self.assistant.announce(f"Exported {self.pipeline.store.stats()['total']} hazards to {paths[0]}")
        return paths

    def clear_hazards(self) -> int:
        now = time.time()
        if self._pending_clear and now - self._pending_clear < 8.0:
            self._pending_clear = 0.0
            n = self.pipeline.store.clear()
            self.btn_clear.configure(text="Clear")
            self.assistant.announce(f"Cleared {n} hazards from the log.")
            return n
        self._pending_clear = now
        self.btn_clear.configure(text="Confirm?")
        self.after(8000, lambda: self._reset_clear_button(now))
        self.assistant.announce("Press Clear again to delete every logged hazard.")
        return 0

    def _reset_clear_button(self, stamp: float) -> None:
        if self._pending_clear == stamp:
            self._pending_clear = 0.0
            self.btn_clear.configure(text="Clear")

    def toggle_mute(self) -> None:
        self.set_mute(not self.announcer.mute)

    def show_help(self) -> None:
        messagebox.showinfo(
            f"{APP_NAME} - help",
            "Demo      synthetic dashcam with potholes and speed humps\n"
            "Camera    live webcam / USB camera\n"
            "Video     run a recorded drive\n\n"
            "Keys: SPACE pause, D demo, C clear, E export, S snapshot,\n"
            "      M mute, + / - sensitivity, Q quit\n\n"
            "Commands: status, what's ahead, how many potholes, export,\n"
            "          snapshot, clear, mute, units imperial, speed 40,\n"
            "          sensitivity 1.4, pause, help",
        )

    # --------------------------------------------------------- assistant API
    def set_mute(self, mute: bool) -> None:
        self.announcer.mute = bool(mute)
        self.cfg.beep = not mute
        self.btn_mute.configure(text="Unmute" if mute else "Mute")

    def set_units(self, units: str) -> None:
        value = self.pipeline.set_units(units)
        self.renderer.set_units(value)
        self.assistant.units = value
        self._refresh_status()

    def set_sensitivity(self, value: float) -> float:
        out = self.pipeline.set_sensitivity(value)
        self.assistant.announce(f"Sensitivity {out:.2f}.")
        return out

    def set_speed(self, value: float) -> float:
        return self.pipeline.set_speed(value)

    def set_paused(self, paused: bool) -> None:
        self.pipeline.set_paused(paused)
        self.btn_pause.configure(text="Resume" if paused else "Pause")

    # ---------------------------------------------------------------- events
    def _on_alert(self, hazard: dict) -> None:
        self._alert_flash = time.time()
        self.announcer.alert(hazard["severity"])
        units = self.pipeline.units
        kind = "Hump" if hazard["kind"] == "hump" else "Pothole"
        line = (
            f"{kind} ahead in {fmt_dist(hazard['distance_m'], units)}, "
            f"{hazard['severity']} severity."
        )
        self.assistant.announce(line)
        self.announcer.say(line)

    def _on_new_hazard(self, hazard: dict) -> None:
        kind = "hump" if hazard["kind"] == "hump" else "pothole"
        print(
            f"logged {kind} #{hazard['id']} {hazard['severity']} "
            f"({hazard['confidence'] * 100:.0f}%) at {hazard['lat']:.5f},{hazard['lng']:.5f}"
        )

    # ------------------------------------------------------------- rendering
    def _route_points(self) -> list:
        if self.pipeline.source_name == "demo" and self.pipeline._route is not None:
            return self.pipeline._route.points
        return []

    def _compose(self):
        now = time.time()
        info = self.last_info
        if info is None:
            blank = type("Info", (), {})()
            blank.frame = None
            blank.detections = []
            blank.pose = self.pipeline.pose
            blank.ahead = []
            blank.alert = None
            blank.fps = 0.0
            blank.trip_m = self.pipeline.trip_m
            info = blank
        return self.renderer.compose(
            info,
            self.pipeline.stats(),
            self.assistant.last_reply,
            muted=self.announcer.mute,
            paused=self.pipeline.paused,
            route_pts=self._route_points(),
            alert_flash=self._alert_flash,
        )

    def _tick(self) -> None:
        try:
            if self.pipeline.running and not self.pipeline.paused:
                info = self.pipeline.step()
                if info is not None:
                    self.last_info = info
                    self._empty = 0
                else:
                    self._empty += 1
                    if self._empty == 20:
                        self.assistant.announce("End of the drive. Press Demo to run it again.")
                        self.status_var.set("source ended")
            img = self._compose()
            self._show(img)
            self._refresh_status()
        except Exception as exc:  # keep the window alive for a recoverable error
            print(f"pipeline error: {exc}")
            self.assistant.announce(f"Detector error: {exc}")
        self.after(15, self._tick)

    def _show(self, img) -> None:
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        win_w, win_h = self.winfo_width(), self.winfo_height()
        if win_w < 480 or win_h < 400:
            win_w, win_h = min(sw - 80, W), min(sh - 120, H)
        scale = min(win_w / W, (win_h - 96) / H, 1.0)
        if scale < 0.999:
            pil = pil.resize((max(1, int(W * scale)), max(1, int(H * scale))), Image.LANCZOS)
        self._tkimg = ImageTk.PhotoImage(pil)
        self.label.configure(image=self._tkimg)

    def _refresh_status(self) -> None:
        stats = self.pipeline.store.stats()
        pose = self.pipeline.pose
        units = self.pipeline.units
        speed = pose.speed_kmh * (0.621371 if units == "imperial" else 1.0)
        unit = "mph" if units == "imperial" else "km/h"
        sens = self.pipeline.sensitivity
        self.status_var.set(
            f"{self.pipeline.source_name:6s} | {speed:4.0f} {unit:4s} | "
            f"{stats['potholes']} pot / {stats['humps']} hump | sens {sens:.2f} | "
            f"{self.pipeline.fps:4.1f} fps"
        )

    # ------------------------------------------------------------------ exit
    def _on_close(self) -> None:
        try:
            save_settings(self.cfg)
        except OSError:
            pass
        self.announcer.close()
        self.pipeline.close()
        self.destroy()


def run(cfg: Config) -> None:
    app = RoadPulseUI(cfg)
    app.mainloop()
''')

# ---------------------------------------------------------------- main.py
_load("main", r'''"""Entry point: desktop cockpit by default, scripted run with --headless."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import cv2

from .assistant import Assistant
from .config import Config, ensure_dirs, load_settings, save_settings
from .pipeline import Pipeline
from .render import H, W, Renderer


class HeadlessApp:
    """The slice of the UI that Assistant and the pipeline callbacks need."""

    def __init__(self, pipeline: Pipeline, cfg: Config) -> None:
        self.pipeline = pipeline
        self.cfg = cfg
        self.reply = "Headless run."
        self.announcer = None

    def set_mute(self, mute: bool) -> None:
        self.cfg.beep = not mute

    def set_units(self, units: str) -> None:
        self.pipeline.set_units(units)

    def set_sensitivity(self, value: float) -> float:
        return self.pipeline.set_sensitivity(value)

    def set_speed(self, value: float) -> float:
        return self.pipeline.set_speed(value)

    def set_paused(self, paused: bool) -> None:
        self.pipeline.set_paused(paused)

    def export(self):
        return self.pipeline.store.export(self.cfg.export_dir)

    def snapshot(self, frame=None) -> str:
        return self.pipeline.snapshot(frame, self.cfg.export_dir)

    def clear_hazards(self) -> int:
        return self.pipeline.store.clear()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="roadpulse",
        description="RoadPulse CV - pothole and hump detection for a dashcam.",
    )
    src = p.add_mutually_exclusive_group()
    src.add_argument("--demo", action="store_true", help="synthetic dashcam drive (default)")
    src.add_argument("--camera", nargs="?", const="0", metavar="INDEX",
                     help="webcam / USB camera index (default 0)")
    src.add_argument("--video", metavar="PATH", help="recorded dashcam video")
    src.add_argument("--none", action="store_true", help="start idle (GUI only)")

    p.add_argument("--width", type=int, default=None, help="detector input width (default 640)")
    p.add_argument("--sensitivity", type=float, default=None, help="0.4 - 2.5 (default 1.0)")
    p.add_argument("--confirm-frames", type=int, default=None,
                   help="frames a blob must survive before it is logged")
    p.add_argument("--speed", type=float, default=None, help="assumed speed in km/h")
    p.add_argument("--units", choices=("metric", "imperial"), default=None)
    p.add_argument("--gps", metavar="PORT", default=None, help="serial port, e.g. COM5")
    p.add_argument("--baud", type=int, default=9600)
    p.add_argument("--base-lat", type=float, default=None)
    p.add_argument("--base-lng", type=float, default=None)
    p.add_argument("--db", default=None, help="SQLite path (default data/roadpulse.db)")
    p.add_argument("--no-speech", action="store_true", help="disable spoken alerts")
    p.add_argument("--no-persist", action="store_true", help="do not write settings.json")

    p.add_argument("--headless", action="store_true", help="run without a window")
    p.add_argument("--seconds", type=float, default=20.0, help="headless duration")
    p.add_argument("--out", default="", help="headless: write an annotated mp4 here")
    p.add_argument("--ask", default="", help="headless: run one assistant command at the end")
    p.add_argument("--list", action="store_true", help="print the hazard log and exit")
    p.add_argument("--export", action="store_true", help="export the hazard log and exit")
    p.add_argument("--clear", action="store_true", help="clear the hazard log and exit")
    return p


def apply_args(cfg: Config, args: argparse.Namespace) -> None:
    if args.width:
        cfg.width = max(320, int(args.width))
    if args.sensitivity is not None:
        cfg.sensitivity = max(0.4, min(2.5, args.sensitivity))
    if args.confirm_frames is not None:
        cfg.confirm_frames = max(1, int(args.confirm_frames))
    if args.speed is not None:
        cfg.speed_kmh = max(1.0, min(160.0, args.speed))
    if args.units:
        cfg.units = args.units
    if args.gps:
        cfg.gps_port = args.gps
    if args.baud:
        cfg.gps_baud = int(args.baud)
    if args.base_lat is not None:
        cfg.base_lat = args.base_lat
    if args.base_lng is not None:
        cfg.base_lng = args.base_lng
    if args.db:
        cfg.db_path = args.db
    if args.no_speech:
        cfg.beep = False

    if args.none:
        cfg.autostart = "none"
    elif args.video:
        cfg.autostart = "video"
        cfg.video = args.video
    elif args.camera is not None:
        cfg.autostart = "camera"
        cfg.camera = args.camera
    else:
        cfg.autostart = "demo"


def _print_hazards(pipeline: Pipeline) -> None:
    rows = pipeline.store.all()
    if not rows:
        print("hazard log is empty")
        return
    print(f"{'id':>4}  {'kind':8s} {'severity':8s} {'conf':>5s}  {'lat':>10s} {'lng':>11s}  hits  source")
    for row in rows:
        print(
            f"{row['id']:>4}  {row['kind']:8s} {row['severity']:8s} "
            f"{row['confidence'] * 100:4.0f}%  {row['lat']:10.5f} {row['lng']:11.5f}  "
            f"{row['hits']:>4}  {row['source']}"
        )


def run_headless(cfg: Config, args: argparse.Namespace) -> int:
    ensure_dirs(cfg)
    pipeline = Pipeline(cfg)
    app = HeadlessApp(pipeline, cfg)
    assistant = Assistant(app, cfg.units)
    renderer = Renderer(cfg.units)

    kind = cfg.autostart
    path = cfg.video
    if kind == "none":
        kind = "demo"
    if not pipeline.start(kind, path):
        print(f"error: could not open {kind} {path}".strip(), file=sys.stderr)
        pipeline.close()
        return 2

    writer = None
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(args.out, fourcc, max(10.0, min(60.0, cfg.fps)), (W, H))
        if not writer.isOpened():
            print(f"error: cannot write {args.out}", file=sys.stderr)
            writer = None
            pipeline.close()
            return 3

    pipeline.on_new_hazard = lambda h: print(
        f"  + {h['kind']} #{h['id']} {h['severity']} "
        f"{h['confidence'] * 100:.0f}% at {h['distance_m']:.0f} m"
    )
    pipeline.on_alert = lambda h: print(
        f"  ! {h['kind']} ahead {h['distance_m']:.0f} m ({h['severity']})"
    )

    max_frames = int(max(1.0, args.seconds) * max(5.0, cfg.fps)) if args.seconds > 0 else 10 ** 9
    frames = 0
    alerts = 0
    t0 = time.time()
    last_info = None
    while frames < max_frames:
        info = pipeline.step()
        if info is None:
            break
        last_info = info
        alerts += 1 if info.alert else 0
        if writer is not None:
            img = renderer.compose(
                info, pipeline.stats(), assistant.last_reply,
                muted=not cfg.beep, route_pts=pipeline._route.points if pipeline._route else [],
            )
            writer.write(img)
        if info.new_hazards:
            for h in info.new_hazards:
                if h["hits"] == 1:
                    assistant.announce(
                        f"New {h['kind']} logged, {h['severity']} severity."
                    )
        frames += 1
        if frames % 60 == 0:
            print(f"  {frames} frames, {pipeline.trip_m / 1000:.2f} km, "
                  f"{pipeline.store.stats()['total']} hazards")
        if cfg.autostart == "video" and frames >= max_frames:
            break

    elapsed = time.time() - t0
    if writer is not None:
        writer.release()

    stats = pipeline.stats()
    summary = {
        "source": kind,
        "path": path,
        "frames": frames,
        "seconds": round(elapsed, 2),
        "detector_fps": round(frames / elapsed, 1) if elapsed else 0.0,
        "distance_m": round(pipeline.trip_m, 1),
        "hazards_total": stats["total"],
        "potholes": stats["potholes"],
        "humps": stats["humps"],
        "session_new": stats["session"],
        "alert_frames": alerts,
        "out": args.out or None,
        "position": [round(pipeline.pose.lat, 5), round(pipeline.pose.lng, 5)],
    }
    print(json.dumps(summary, indent=2))

    if args.ask:
        print(f"\n> {args.ask}")
        print(f"< {assistant.handle(args.ask)}")
    if args.out:
        print(f"video written to {os.path.abspath(args.out)}")

    pipeline.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    try:  # keep OpenCV's FFmpeg chatter out of the terminal
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    cfg = load_settings(Config())
    apply_args(cfg, args)
    ensure_dirs(cfg)

    if args.list or args.export or args.clear:
        pipeline = Pipeline(cfg)
        if args.clear:
            n = pipeline.store.clear()
            print(f"cleared {n} hazards")
        if args.export:
            csv_path, json_path = pipeline.store.export(cfg.export_dir)
            print(f"exported to {csv_path} and {json_path}")
        if args.list:
            _print_hazards(pipeline)
        pipeline.close()
        return 0

    if args.headless or args.out:
        code = run_headless(cfg, args)
    else:
        from .ui import run as run_ui

        run_ui(cfg)
        code = 0

    if not args.no_persist:
        try:
            save_settings(cfg)
        except OSError as exc:
            print(f"warning: could not save settings: {exc}", file=sys.stderr)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
''')


if __name__ == "__main__":
    sys.exit(sys.modules["roadpulse.main"].main())
