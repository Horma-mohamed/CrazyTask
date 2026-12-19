"""Compare name-only and model-generated descriptions on saved camera frames."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def ask(model: str, target: str, image: Path, descriptions: list[str] | None) -> dict:
    if descriptions is None:
        appearance = "No appearance description is provided."
    else:
        appearance = (
            "Another model suggested these possible appearances without seeing the image. "
            "They may be wrong; use visible evidence instead of assuming any is true: "
            + " | ".join(descriptions)
        )
    prompt = (
        f"Look at the camera image. Is the object named '{target}' visible? "
        f"{appearance} Return JSON with visible (boolean) and evidence (one short "
        "sentence naming what you actually see). If uncertain, use false."
    )
    schema = {
        "type": "object",
        "properties": {"visible": {"type": "boolean"}, "evidence": {"type": "string"}},
        "required": ["visible", "evidence"], "additionalProperties": False,
    }
    body = json.dumps({
        "model": model, "messages": [{"role": "user", "content": prompt,
                                   "images": [base64.b64encode(image.read_bytes()).decode("ascii")]}],
        "stream": False, "format": schema, "options": {"temperature": 0, "num_predict": 160},
    }).encode()
    started = perf_counter()
    request = Request("http://127.0.0.1:11434/api/chat", body,
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        reply = json.load(response)
    content = reply["message"]["content"]
    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        return {"seconds": round(perf_counter() - started, 3),
                "visible": None, "evidence": "", "error": "Model returned incomplete JSON"}
    if not isinstance(result.get("visible"), bool):
        return {"seconds": round(perf_counter() - started, 3),
                "visible": None, "evidence": "", "error": "Model omitted boolean visible"}
    return {"seconds": round(perf_counter() - started, 3),
            "visible": result["visible"], "evidence": result.get("evidence", "")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--descriptions", type=Path, required=True,
                        help="JSON output from jevol_description_probe.py")
    parser.add_argument("--positive-image", type=Path, action="append", default=[])
    parser.add_argument("--negative-image", type=Path, action="append", default=[])
    parser.add_argument("--vision-model", default="ahmadwaqar/smolvlm2-500m-video:q8")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "results/description-perception-probe.json")
    args = parser.parse_args()
    if not args.positive_image or not args.negative_image:
        parser.error("Provide at least one positive and one negative camera image")
    descriptions = json.loads(args.descriptions.read_text(encoding="utf-8"))["descriptions"]
    if not isinstance(descriptions, list) or not all(isinstance(x, str) for x in descriptions):
        parser.error("Description file must contain a list of strings")
    runs = []
    report = {"target": args.target, "vision_model": args.vision_model,
              "descriptions": descriptions, "runs": runs}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for expected, images in ((False, args.negative_image), (True, args.positive_image)):
        for image in images:
            for mode, hints in (("name_only", None), ("generated_descriptions", descriptions)):
                decision = ask(args.vision_model, args.target, image, hints)
                result = {"image": str(image.resolve()), "expected_visible": expected,
                          "mode": mode, **decision}
                runs.append(result)
                print(json.dumps({"image": image.name, "expected": expected,
                                  "mode": mode, **decision}), flush=True)
                args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {args.output}", flush=True)


if __name__ == "__main__":
    main()
