# CrazyTask V3

An embodied drone agent for Gazebo. Give it a natural-language instruction such as **“Find the banana and land beside it.”** Qwen turns the instruction into ordered tool calls. YOLO and the simulator pose provide evidence about where the object is. The flight harness executes the actions and checks the outcome before advancing.

## What the agent can do

| Action | How V3 verifies it |
| --- | --- |
| `find` | Runs a direct survey. YOLO detections are matched to the drone's pose and projected into the occupancy map. A target is confirmed when at least three accepted hits form a spatially consistent cluster. |
| `land_beside` | Uses the confirmed position to choose a clear nearby floor site, flies there, and checks the final touchdown samples. |

If the direct survey cannot confirm a target, V3 can use observed landmarks to select regions for inspection. When a goal fails, the mission runner attempts recovery and checks the landing. The supported task scope is object search and landing on the nearby floor. An independent inspection command and landing on furniture are outside that scope.

## Run the banana mission with the viewer

1. Prepare the CrazySim and Crazyswarm2 runtime in the `uav-mouse-ros` Docker container. The tested setup uses Ubuntu WSL, WSLg, ROS 2 Humble, Gazebo Garden, and Ollama with `qwen3:1.7b`. The prepared room assets and map must match. [Simulator and container setup](LOCAL_MOUSE.md)
2. In WSL, open the `Crazy Task Version 3` folder. For cloud YOLO, set `UAV_YOLO_ENDPOINT` to the deployment's base URL and supply the API key through `ULTRALYTICS_API_KEY` or the private WSL key file described in the setup. Set `UAV_DETECTOR=local` to use a prepared YOLO11 Nano model instead.
3. Run the mission. The launcher opens the Gazebo viewer. It uses `/uav` as the project path inside Docker by default. If your checkout is mounted or staged at another container path, export `UAV_CONTAINER_PROJECT` with that path before launching.

```bash
bash run_simulation/mouse_viewer.sh mission "Find the banana and land beside it"
```

The launcher writes a log under `.local/` in the container project. Look for `Subgoal outcome`, `Touchdown samples`, and `Mission complete.` to verify the result.

## How the code is organized

| Folder | Responsibility |
| --- | --- |
| [Agent](crazytask/agent/) | `planner_agent.py` interprets the task, validates the ordered plan, and decides whether to advance, finish, or abort. `qwen_client.py` handles model calls. |
| [Harness](crazytask/harness/) and [tools](crazytask/tools/) | `mission_runner.py` dispatches `find_target.py` and `land_beside.py`, records their outcomes, and handles recovery. |
| [Search](crazytask/search/), [perception](crazytask/perception/), and [mapping](crazytask/mapping/) | Direct surveys, regional fallback, camera detections, and occupancy-map queries. |
| [Flight](crazytask/flight/) | Drone and ROS integration, path planning, clearance checks, and touchdown verification. |
| [Simulator launch](run_simulation/) and [evaluation](evaluation/) | Scene preparation, the WSL launcher, stability trials, and log export. The mission entry point is [scripts/main.py](scripts/main.py). |

See the [architecture overview](docs/architecture-overview.png) for the system diagram.

## Evaluation

Earlier V3 viewer runs completed the banana mission in eight flight commands, with touchdown roughly 0.55–0.57 m from the **estimated** banana position. After the source reorganization, Python import checks and the launcher smoke tests passed. The latest viewer rerun reported cloud detection and Qwen timeouts. The search did not confirm the target, and the recovery touchdown missed the harness's verification tolerance.

See the [V3 run index and attempt CSV](evaluation/run-logs/README.md) for the saved test attempts and [earlier prototype excerpts](evaluation/run-logs/prototype-excerpts.md) for SmolVLM, Jevol, and scripted control trials.

Export local logs as JSONL episodes and a CSV results table from the project folder:

```bash
python3 -m evaluation.export_evaluation .local/<run-name>.log --out .local/evaluation
```

## Research credit

Adapted from the code by Marin MaletiÄ‡, Marijana Peti, Tamara PetroviÄ‡, and Stjepan Bogdan for [Spatial-Semantic Reasoning using Large Language Models for Efficient UAV Search Operations](https://doi.org/10.1109/ECMR65884.2025.11163229), ECMR 2025. The [authorsâ€™ source revision](https://github.com/larics/UAV-LLM-semantic-reasoning/tree/b45f9f4) documents the original method.
