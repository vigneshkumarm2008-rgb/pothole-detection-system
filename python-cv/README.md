# RoadPulse CV

Pothole and speed-hump detection for a dashcam, in Python. It runs a classical
OpenCV pipeline on every frame, projects what it finds onto a map, warns you
before you reach it, and keeps a SQLite log you can export.

There is no model to download and no API key. If you have a webcam, a dashcam
clip, or a USB GPS dongle, it will use it; otherwise the built-in synthetic
drive gives you a full demo.

![RoadPulse CV cockpit](preview.png)

```
+-------------------------------------------------------------+
|  dashcam with boxes        |  next hazards, nearest first    |
|  + alert banner            |                                 |
|----------------------------|  radar: road, hazards, heading  |
|  speed / trip / counts     |                                 |
|  Saarthi (assistant)       |                                 |
+-------------------------------------------------------------+
```

## Install

Python 3.10+ (tested on 3.12, Windows).

```bat
cd python-cv
python -m pip install -r requirements.txt
```

`requirements.txt` installs NumPy, OpenCV, Pillow and pyserial. Speech is
optional: `python -m pip install pyttsx3` and alerts are spoken as well as
beeped.

## Run

```bat
python run.py                     :: demo drive (default)
python run.py --camera 0          :: webcam / USB camera
python run.py --video drive.mp4   :: recorded clip
python run.py --demo --speed 45   :: faster demo
```

On Windows you can also double-click `run.bat` (or run it from a terminal). It
uses the per-user Python 3.12 install if present, otherwise `python` from PATH.
If `python` is not on PATH, install Python from python.org with "Add python.exe
to PATH" ticked, or use `run.bat`.

The window has buttons for Demo, Camera, Video, Pause, Snapshot, Export, Clear
and Mute. The text box at the bottom is Saarthi.

### Keys

| Key | Action |
| --- | --- |
| `Space` | pause / resume |
| `D` | restart the demo drive |
| `C` | clear the hazard log (press twice) |
| `E` | export CSV + JSON |
| `S` | save a PNG of the cockpit |
| `M` | mute beeps |
| `+` / `-` | detection sensitivity |
| `Q` | quit |

### Saarthi commands

`status` - `what's ahead` - `how many potholes` - `export` - `snapshot` -
`clear` (asks to confirm) - `mute` / `unmute` - `units imperial` -
`sensitivity 1.4` - `speed 40` - `pause` / `resume` - `explain` - `help`

Replies appear in the Saarthi strip and in the console. Nothing leaves the
machine.

## How detection works

Every frame is cropped to the road region below the horizon and converted to
grayscale.

**Potholes** are dark blobs, so two masks are combined:

1. *local darkness* - the difference between the frame and a heavily blurred
   copy of itself, which highlights anything darker than its surroundings;
2. *black-hat morphology* - responds to dark regions smaller than the kernel,
   which separates potholes from long shadows and lane seams.

The intersection is restricted to a road trapezoid, cleaned with open/close,
and each contour is filtered on area, aspect ratio, fill ratio, and the contrast
between the blob and a ring around it. Surviving candidates are tracked across
frames; a blob must persist for `--confirm-frames` (default 4) before it is
logged, which kills most one-frame noise.

**Speed humps** are raised, usually painted bands. The detector looks for wide
(over 13% of the frame), short, very bright regions on the road and requires
that a stripe row is *solidly* bright - at least 52% of the row - so asphalt
speckle and thin lane dashes do not qualify.

**Distance** comes from the ground-contact line: `distance = f * camera_height /
(y_bottom - horizon)`, with `f = 1.15 * width` and a 1.25 m camera height.
It is a monocular estimate, accurate to roughly 20% at 5-30 m and worse beyond
that. Detection positions are then projected to latitude/longitude using the
current heading and stored; repeat hits within 9 m merge into one hazard and
raise its hit count.

**Severity** is high under 12 m or for a large blob, medium under 26 m, low
otherwise. For humps the thresholds are 15 m and 27 m.

## Where the position comes from

| Source | Heading / position |
| --- | --- |
| `--demo` | scripted 4.3 km loop around MG Road, Bengaluru |
| `--camera` / `--video` | dead reckoning from `--base-lat/--base-lng` at the configured speed |
| `--gps COM5` | NMEA `$GPRMC` / `$GPGGA` from a serial GPS, speed included |

Dead reckoning is honest about what it is: the app labels the source `LIVE / DR`
in the header. With a GPS fix it switches to `LIVE GPS` automatically.

## Data

Hazards live in `data/roadpulse.db` (SQLite). Nothing is uploaded.

```bat
python run.py --list                 :: print the log
python run.py --export               :: exports/hazards_<stamp>.csv and .json
python run.py --clear                :: wipe the log
```

SQLite schema:

```sql
hazards(id, kind, lat, lng, severity, confidence, source, ts, hits, note)
```

`kind` is `pothole` or `hump`; `source` is `demo`, `camera` or manual (the
Python build has no manual reporting UI, but the column is there for it).

## Headless / batch

```bat
python run.py --headless --seconds 30
python run.py --headless --seconds 30 --out exports/run.mp4
python run.py --video drive.mp4 --seconds 0 --headless --out exports/drive.mp4
```

Headless mode prints a JSON summary (frames, distance, hazard counts, detector
fps, final position) and, with `--out`, writes the full cockpit video. `--seconds
0` processes a whole video.

## Options

```
--width N            detector input width (default 640)
--sensitivity F      0.4 - 2.5, higher finds more (default 1.0)
--confirm-frames N   frames before a detection is logged (default 4)
--speed KMH          assumed speed when there is no GPS
--units metric|imperial
--gps PORT --baud N  serial GPS
--base-lat / --base-lng  start point for dead reckoning
--db PATH            SQLite location
--no-speech          disable speech/beeps
--no-persist         do not save settings
```

Settings you change in the UI (units, sensitivity, speed, camera index, GPS
port, base position) are saved to `data/settings.json`.

## Layout

```
python-cv/
  run.py                  launcher
  requirements.txt
  roadpulse/
    main.py               CLI + headless runner
    ui.py                 Tkinter cockpit
    render.py             1120x688 composite: dashcam, ahead list, radar
    pipeline.py           frame -> detections -> world hazards -> alerts
    detector.py           pothole + hump CV, tracking, NMS
    simulator.py          synthetic dashcam (road, potholes, humps)
    gps.py                demo route, dead reckoning, NMEA reader
    store.py              SQLite hazard log, dedupe, stats, export
    assistant.py          Saarthi intent matcher
    audio.py              beeps (+ speech if pyttsx3 is installed)
    geo.py                haversine, bearing, destination, formatting
    config.py             defaults + settings.json
```

## Limitations

* No deep learning: unusually shaped potholes in poor light can be missed, and
  very dark, wide stains can be false positives. Raise `--sensitivity` to find
  more, lower it to reduce noise.
* Humps are found by their painted band. An unpainted hump, or one seen at dusk
  with no visible paint, will not be detected.
* Distance is monocular and assumes a flat road and a forward-facing camera. A
  steeply pitched camera needs `camera_height_m` / `horizon_ratio` tweaks in
  `detector.py`.
* Speed without GPS is whatever you set with `--speed`; the demo uses its own
  scripted speed.
* There is no turn-by-turn navigation in the Python build - the radar shows the
  road ahead and logged hazards, not a routing engine.
* The demo footage is synthetic. It is there to exercise the whole pipeline,
  not to benchmark real-world recall.
