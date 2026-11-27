"""Audible feedback: alert beeps, and optional speech if pyttsx3 is present."""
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
