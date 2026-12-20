# CrazyTask V3

This simulator project searches a room for one object named by the user. It runs YOLO locally or through a hosted Ultralytics endpoint, uses Qwen to parse the target and choose regions when needed, and projects detections into the room map.

## Run a search

Use WSL and the Gazebo, ROS 2, Crazyswarm2, CrazySim, and Ollama runtime described in [the simulator setup](LOCAL_MOUSE.md). That setup uses a dedicated Docker container. Prepare the matching room assets and map before running a mission.

For cloud YOLO, export `UAV_YOLO_ENDPOINT` with your deployment's base URL and supply `ULTRALYTICS_API_KEY` using the environment or the private WSL key file described in the setup.

```bash
bash run_simulation/mouse_viewer.sh mission "Find the banana"
```

Set `UAV_DETECTOR=local` for local YOLO11 Nano. Omitting the instruction searches for the computer mouse. Qwen plans ordered find and floor-landing-beside subgoals and advances after
each measured outcome. The direct survey skips region inspection if it confirms
the target. Elevated landing is outside the supported actions.

```bash
bash run_simulation/mouse_viewer.sh mission "Find the banana and land beside it"
```

## Source layout

- `crazytask/agent/` interprets the instruction and advances verified subgoals.
- `crazytask/harness/` runs the mission and handles recovery. `crazytask/tools/` exposes target search and nearby landing to the mission loop.
- `crazytask/search/` runs the direct survey and regional fallback. The `perception/`, `mapping/`, and `flight/` modules provide detections, occupancy queries, and vehicle execution.
- `run_simulation/` prepares and launches the scene. The launcher still uses `scripts/main.py` as its mission entry point.
- `evaluation/` contains stability checks and log export. Run the exporter from this directory tree's root with `python3 -m evaluation.export_evaluation <log> --out <output-directory>`.

## Research credit

Adapted from the code by Marin MaletiÄ‡, Marijana Peti, Tamara PetroviÄ‡, and Stjepan Bogdan for [Spatial-Semantic Reasoning using Large Language Models for Efficient UAV Search Operations](https://doi.org/10.1109/ECMR65884.2025.11163229), ECMR 2025. The [authorsâ€™ source revision](https://github.com/larics/UAV-LLM-semantic-reasoning/tree/b45f9f4) documents the original method.
