"""Generate repeatable MedKit placements for bounded visual-search trials.

The simulator reads the XML. The agent receives only camera and flight sensors;
the optional truth JSON is for evaluating whether a search found the target.
"""

import argparse
import json
from pathlib import Path
import random
import xml.etree.ElementTree as ET


POSITIONS = {
    "center": (1.0, 0.0),
    "left": (0.8, 1.0),
    "right": (0.8, -1.0),
}


def make_scene(source: Path, destination: Path, x: float, y: float) -> None:
    if not 0.75 <= x <= 1.1 or not -1.0 <= y <= 1.0:
        raise ValueError("MedKit must stay inside x=0.75..1.1 m, y=-1.0..1.0 m")
    tree = ET.parse(source)
    medkit = tree.find(".//body[@name='medkit']")
    if medkit is None:
        raise ValueError("Scene template has no medkit body")
    medkit.set("pos", f"{x:.4f} {y:.4f} 0.55")
    destination.parent.mkdir(parents=True, exist_ok=True)
    tree.write(destination, encoding="unicode")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=(*POSITIONS, "random"))
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.scenario == "random":
        rng = random.Random(args.seed)
        x, y = rng.uniform(0.75, 1.1), rng.uniform(-1.0, 1.0)
    else:
        x, y = POSITIONS[args.scenario]
    output = args.output or Path(f"results/medkit-{args.scenario}-{args.seed}.xml")
    make_scene(Path("missions/smolvlm_scene.xml"), output, x, y)
    output.with_suffix(".truth.json").write_text(
        json.dumps({"scenario": args.scenario, "seed": args.seed,
                    "medkit_center_m": [x, y, 0.55]}, indent=2), encoding="utf-8")
    print(f"Scene: {output}\nEvaluation truth: {output.with_suffix('.truth.json')}")


if __name__ == "__main__":
    main()
