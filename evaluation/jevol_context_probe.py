"""Compare Jevol's commands with and without researched task context."""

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
    parser.add_argument("--prepared", type=Path, required=True,
                        help="JSON produced by crazytask.communicator")
    parser.add_argument("--image", type=Path, action="append", required=True, dest="images")
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / ".cache/jevol")
    parser.add_argument("--checkpoint", type=Path, default=PROJECT_ROOT / ".cache/jevol-checkpoint")
    parser.add_argument("--include-compact", action="store_true",
                        help="Also test a short alias made from the retrieved page title")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "results/jevol-context-probe.json")
    args = parser.parse_args()
    prepared = json.loads(args.prepared.read_text(encoding="utf-8"))
    original = prepared["original_task"]
    augmented = prepared["augmented_prompt"]
    if original not in augmented or original == augmented:
        parser.error("Prepared file must preserve the original task and add context")
    if not (args.source / "jevol/policy.py").exists():
        parser.error("Jevol source is missing")
    if not (args.checkpoint / "model.safetensors").exists():
        parser.error("Jevol checkpoint is missing")

    sys.path.insert(0, str(args.source.resolve()))
    from jevol.policy import Policy

    started = perf_counter()
    policy = Policy(args.checkpoint, backend="cuda", device="cpu", dtype="float32", graphs=False)
    report = {
        "model": "racineai/Jevol-0.6B", "prepared_file": str(args.prepared.resolve()),
        "original_task": original, "augmented_prompt": augmented,
        "load_seconds": round(perf_counter() - started, 3), "runs": [],
    }
    prompts = [("original", original)]
    if args.include_compact and prepared.get("references"):
        reference = prepared["references"][0]
        prompts.append(("compact_reference", original + "\nObject reference (not a camera observation): "
                        + reference["target"] + " is a " + reference["title"] + "."))
    prompts.append(("augmented", augmented))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for image_path in args.images:
        with Image.open(image_path) as image:
            for mode, mission in prompts:
                started = perf_counter()
                decision = policy.act([image], [mission])[0]
                result = {
                    "image": str(image_path.resolve()), "image_size": list(image.size),
                    "mode": mode, "seconds": round(perf_counter() - started, 3),
                    "decision": decision,
                }
                report["runs"].append(result)
                args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
                print(json.dumps({"image": image_path.name, "mode": mode,
                                  "seconds": result["seconds"],
                                  "command": {key: decision[key] for key in ("forward", "yaw", "up", "right")},
                                  "top": decision["top"]}), flush=True)
    print(f"Saved {args.output}", flush=True)


if __name__ == "__main__":
    main()
