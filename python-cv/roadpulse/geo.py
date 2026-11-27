"""Small geographic helpers used by the store, radar, and map."""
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
