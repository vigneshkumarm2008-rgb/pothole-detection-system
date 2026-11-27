"""Desktop cockpit for RoadPulse CV (Tkinter + Pillow)."""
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
