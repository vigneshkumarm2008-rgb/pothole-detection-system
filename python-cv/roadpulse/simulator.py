"""Synthetic dashcam footage used by the demo mode.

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
