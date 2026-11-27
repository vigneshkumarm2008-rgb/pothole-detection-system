"""Classical-CV pothole detector.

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
