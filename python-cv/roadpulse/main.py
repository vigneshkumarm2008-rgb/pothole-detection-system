"""Entry point: desktop cockpit by default, scripted run with --headless."""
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
