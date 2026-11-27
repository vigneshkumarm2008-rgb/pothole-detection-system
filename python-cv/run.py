#!/usr/bin/env python3
"""RoadPulse CV launcher.

    python run.py --demo
    python run.py --camera 0
    python run.py --video drive.mp4 --speed 30
"""
import sys

from roadpulse.main import main

if __name__ == "__main__":
    sys.exit(main())
