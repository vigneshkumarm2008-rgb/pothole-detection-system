"""Saarthi - the in-app driving assistant.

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
