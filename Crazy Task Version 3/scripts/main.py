#!/usr/bin/env python3
"""Compatibility entry point for the V3 simulator launcher."""

from pathlib import Path
import sys


def main():
    project_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project_root))
    from crazytask.harness.mission_runner import run_mission

    return run_mission(project_root)


if __name__ == "__main__":
    raise SystemExit(main())
