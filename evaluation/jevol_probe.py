"""Measure Jevol's decisions on saved CrazyTask camera frames, without flying."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / ".cache/jevol")
    parser.add_argument("--checkpoint", type=Path, default=PROJECT_ROOT / ".cache/jevol-checkpoint")
    parser.add_argument("--image", type=Path, action="append", dest="images")
    parser.add_argument("--mission", default="Find the first-aid kit and approach it, then stop.")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "results/jevol-probe.json")
    args = parser.parse_args()

    image_paths = args.images or [
        PROJECT_ROOT / "results/medkit-left-start.jpg",
        PROJECT_ROOT / "results/smolvlm-scene-frame.jpg",
    ]
    if not (args.source / "jevol/policy.py").exists():
        parser.error(f"Jevol source is missing at {args.source}")
    if not (args.checkpoint / "model.safetensors").exists():
        parser.error(f"Jevol checkpoint is missing at {args.checkpoint}")
    sys.path.insert(0, str(args.source.resolve()))
    from jevol.policy import Policy

    started = perf_counter()
    policy = Policy(args.checkpoint, backend="cuda", device="cpu", dtype="float32", graphs=False)
    load_seconds = perf_counter() - started
    runs = []
    for image_path in image_paths:
        with Image.open(image_path) as image:
            original_size = list(image.size)
            started = perf_counter()
            decision = policy.act([image], [args.mission])[0]
            duration = perf_counter() - started
        result = {
            "image": str(image_path.resolve()),
            "image_size": original_size,
            "seconds": round(duration, 3),
            "decision": decision,
        }
        runs.append(result)
        print(json.dumps({k: v for k, v in result.items() if k != "decision"} | {
            "command": {k: decision[k] for k in ("forward", "yaw", "up", "right")},
            "top": decision["top"],
        }, indent=2), flush=True)
    report = {
        "model": "racineai/Jevol-0.6B",
        "mission": args.mission,
        "backend": policy.info(),
        "load_seconds": round(load_seconds, 3),
        "runs": runs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
