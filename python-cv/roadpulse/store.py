"""SQLite-backed hazard store.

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
