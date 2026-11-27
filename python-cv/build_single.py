"""Build a single-file version of RoadPulse CV.

Each module is embedded verbatim and registered in sys.modules before the next
one loads, so the normal ``from .geo import ...`` imports keep working.  The
result runs exactly like the package, from one .py file.
"""
from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.abspath(__file__))
MODULES = [
    "geo", "config", "detector", "simulator", "gps", "store",
    "pipeline", "assistant", "audio", "render", "ui", "main",
]

HEADER = '''#!/usr/bin/env python3
"""RoadPulse CV - single-file build.

Pothole and hump detection for a dashcam, with a desktop cockpit, a hazard
log, a local assistant and a demo drive.  Generated from the modular package
in this project; both builds are equivalent.

    python roadpulse_single.py
    python roadpulse_single.py --camera 0
    python roadpulse_single.py --video drive.mp4
    python roadpulse_single.py --demo --headless --seconds 20 --out run.mp4

Requires: numpy, opencv-python, Pillow (pyserial only for a serial GPS).
"""
import sys
import types

_PKG = "roadpulse"
_pkg = types.ModuleType(_PKG)
_pkg.__path__ = []
sys.modules[_PKG] = _pkg


def _load(name, source):
    module = types.ModuleType(_PKG + "." + name)
    module.__package__ = _PKG
    sys.modules[module.__name__] = module
    setattr(_pkg, name, module)
    exec(compile(source, "<roadpulse/" + name + ".py>", "exec"), module.__dict__)
    return module


'''

FOOTER = '''
if __name__ == "__main__":
    sys.exit(sys.modules["roadpulse.main"].main())
'''


def main() -> None:
    chunks = [HEADER]
    for name in MODULES:
        path = os.path.join(ROOT, "roadpulse", name + ".py")
        with open(path, "r", encoding="utf-8") as fh:
            source = fh.read()
        if "'''" in source:
            raise SystemExit(f"{name}.py contains a triple single quote")
        chunks.append(f"# ---------------------------------------------------------------- {name}.py\n")
        chunks.append(f'_load("{name}", r\'\'\'{source}\'\'\')\n\n')
    chunks.append(FOOTER)
    out = os.path.join(ROOT, "roadpulse_single.py")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("".join(chunks))
    print(f"wrote {out} ({os.path.getsize(out)} bytes)")


if __name__ == "__main__":
    main()
