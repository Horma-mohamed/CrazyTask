"""Generate the optional medkit world without modifying the source room."""
import argparse
import math
from pathlib import Path
import xml.etree.ElementTree as ET


def prepare_world(source, destination, scene, sync, pose=None):
    tree = ET.parse(source)
    world = tree.getroot().find("world")
    if world is None:
        raise ValueError("Expected a world in the base scene")
    if sync:
        world.find(".//max_step_size").text = "0.001"
        world.find(".//real_time_factor").text = "0.5"
    if scene == "red_medkit":
        asset = Path(__file__).resolve().parents[1] / "scenes/red_medkit.sdf"
        medkit = ET.parse(asset).getroot().find("model")
        if pose:
            x, y, z, yaw = map(float, pose.split())
            if not all(math.isfinite(v) for v in (x, y, z, yaw)) or z < 0:
                raise ValueError("Medkit pose must be finite with a nonnegative height")
            medkit.find("pose").text = f"{x} {y} {z} 0 0 {yaw}"
        world.append(medkit)
        print(f"Scene: {scene}; medkit ground truth: {medkit.findtext('pose')}", flush=True)
    else:
        print("Scene: baseline", flush=True)
    tree.write(destination, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("destination")
    parser.add_argument("--scene", choices=("baseline", "red_medkit"), required=True)
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--medkit-pose")
    args = parser.parse_args()
    prepare_world(args.source, args.destination, args.scene, args.sync, args.medkit_pose)
