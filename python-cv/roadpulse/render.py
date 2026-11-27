"""Composited cockpit image: dashcam, hazard list, radar and status strip.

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
