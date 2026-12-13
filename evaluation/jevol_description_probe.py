"""Test model-generated target descriptions against Jevol on saved camera frames."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter
from urllib.request import Request, urlopen

from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def generate_descriptions(target: str, task: str, model: str) -> tuple[list[str], float]:
    """Ask a language model for hypotheses without showing it the camera image."""
    schema = {
        "type": "object",
        "properties": {
            "descriptions": {
                "type": "array", "minItems": 3, "maxItems": 4,
                "items": {"type": "string"},
            },
        },
        "required": ["descriptions"],
        "additionalProperties": False,
    }
    prompt = (
        "A drone has this user task: " + task + "\n"
        "The named visual target is: " + target + "\n"
        "Without seeing any camera image, generate 3 or 4 distinct, short, plausible "
        "descriptions of the target's own visible appearance. Vary form, markings, "
        "and color when uncertain; do not repeat one stereotypical appearance in "
        "every description. Include at least one plausible nonstandard appearance. "
        "Do not invent its location, surrounding objects, lighting, or background. "
        "These are hypotheses, not facts about the scene. Do not choose a flight "
        "action. Return only JSON."
    )
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": schema,
        "options": {"temperature": 0.3, "num_predict": 250},
    }).encode()
    request = Request("http://127.0.0.1:11434/api/chat", body,
                      {"Content-Type": "application/json"})
    started = perf_counter()
    with urlopen(request, timeout=180) as response:
        reply = json.load(response)
    elapsed = perf_counter() - started
    result = json.loads(reply["message"]["content"])
    descriptions = result.get("descriptions")
    if not isinstance(descriptions, list) or not 3 <= len(descriptions) <= 4 or not all(
        isinstance(item, str) and item.strip() for item in descriptions
    ):
        raise ValueError(f"Unexpected description response: {result}")
    return [item.strip() for item in descriptions], elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, help="Object named in the task")
    parser.add_argument("--task", required=True, help="User's original task")
    parser.add_argument("--image", type=Path, action="append", required=True, dest="images")
    parser.add_argument("--language-model", default="qwen3-vl:2b-instruct")
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / ".cache/jevol")
    parser.add_argument("--checkpoint", type=Path, default=PROJECT_ROOT / ".cache/jevol-checkpoint")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "results/jevol-description-probe.json")
    args = parser.parse_args()
    if not (args.source / "jevol/policy.py").exists():
        parser.error(f"Jevol source is missing at {args.source}")
    if not (args.checkpoint / "model.safetensors").exists():
        parser.error(f"Jevol checkpoint is missing at {args.checkpoint}")

    descriptions, language_seconds = generate_descriptions(args.target, args.task, args.language_model)
    print(json.dumps({"descriptions": descriptions, "seconds": round(language_seconds, 3)}, indent=2),
          flush=True)
    sys.path.insert(0, str(args.source.resolve()))
    from jevol.policy import Policy

    started = perf_counter()
    policy = Policy(args.checkpoint, backend="cuda", device="cpu", dtype="float32", graphs=False)
    load_seconds = perf_counter() - started
    prompts = [("original", args.task)] + [
        (f"description_{i}", f"{args.task} The target may look like {description}")
        for i, description in enumerate(descriptions, 1)
    ]
    runs = []
    for image_path in args.images:
        with Image.open(image_path) as image:
            for label, prompt in prompts:
                started = perf_counter()
                decision = policy.act([image], [prompt])[0]
                result = {
                    "image": str(image_path.resolve()), "image_size": list(image.size),
                    "prompt_label": label, "prompt": prompt,
                    "seconds": round(perf_counter() - started, 3), "decision": decision,
                }
                runs.append(result)
                print(json.dumps({"image": image_path.name, "prompt_label": label,
                                  "seconds": result["seconds"],
                                  "command": {k: decision[k] for k in ("forward", "yaw", "up", "right")},
                                  "top": decision["top"]}), flush=True)
    report = {
        "target": args.target, "task": args.task, "language_model": args.language_model,
        "descriptions": descriptions, "language_seconds": round(language_seconds, 3),
        "jevol_model": "racineai/Jevol-0.6B", "jevol_load_seconds": round(load_seconds, 3),
        "runs": runs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {args.output}", flush=True)


if __name__ == "__main__":
    main()
