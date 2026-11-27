"""Position sources: a scripted demo route, dead reckoning, or a serial GPS.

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
