# Local computer mouse search


## Hosted YOLO11 Large

The viewer's mission uses the deployed YOLO11 Large detector and 640 × 640
camera and inference settings by default. From the UAV checkout in WSL,
load the deployment API key without echoing it and start the viewer.

```bash
read -rsp 'Ultralytics deployment API key: ' ULTRALYTICS_API_KEY
printf '\n'
export ULTRALYTICS_API_KEY
bash run_simulation/mouse_viewer.sh mission
```

To reuse the key across WSL sessions, save only the key on the first line of
`~/.config/uav-semantic-reasoning/ultralytics.key`. Keep this file private.
An exported `ULTRALYTICS_API_KEY` takes precedence over the file.

Cloud inference uses a 12-second socket timeout. A result can be used for
up to 15 seconds after frame reception, provided it matches a recorded pose.

To look for a different object, pass a single quoted target name or search
instruction. Without an instruction, the mission searches for the computer mouse.

```bash
bash run_simulation/mouse_viewer.sh mission "Find the laptop near the dining area."
```

The planner searches for one supported detector class. Context such as "near the
dining area" informs the search, but does not distinguish or verify a specific
laptop if the scene contains several. Choose an object that exists in the room.
You can also set an exported `UAV_TARGET` for repeated launches. The command-line
instruction takes precedence.

Use `UAV_DETECTOR=local bash run_simulation/mouse_viewer.sh mission` to return
to YOLO11 Nano. Use `UAV_YOLO_ENDPOINT` to select a different deployment base
URL. Local and cloud modes both accept `UAV_CAMERA_SIZE` and `UAV_IMAGE_SIZE`.
Cloud timestamps match camera and pose receive times on the same host.
Failed or stale requests do not add detections to the map.


This checkout uses Ollama for the existing target parser and semantic search
calls. The default model is qwen3:1.7b. No OpenAI key is needed. Candidate
coordinates come from the original DBSCAN centroids. The model selects an
observed label, with instance IDs and positions when labels repeat. The
selection string replaces the original free-form explanation.

The simulation uses the original room and the bundled data/crazysim_octomap.bt.
The downloaded scene and yolo11n.pt are local files under .local. YOLO11 Nano
runs on CPU at the original 0.5 threshold. The search target remains the
default in crazytask/harness/mission_runner.py. The original success condition is
a detected target cluster. It does not certify approach or return home.

## Start on this laptop

Start Docker Desktop and Windows Ollama. In Ubuntu WSL, from the repository
root, run the following with the existing container installed.

    bash run_simulation/mouse_viewer.sh

The named Docker container uav-mouse-ros holds the Linux dependencies and
the simulator build. Its mounts include this checkout at /uav, WSL display
sockets and the read-only CrazySim source at /sim. The launch script uses
the container copy of the firmware and a dedicated cf_1 configuration on
udp://127.0.0.1:19850. Use only for simulation. Never run two instances.
The viewer requires an active WSLg session. Ctrl+C ends the foreground
session. Run docker stop uav-mouse-ros to stop the container if needed.

## What to check

- The Gazebo window shows the original furnished room.
- The YOLO window shows live camera images. The detector and pose topics
  must publish before the search starts.
- The terminal prints the requested class, semantic selections and search
  results. A plausible helper selection is not a target detection.
- CPU rendering and detection may make the simulation run slowly.
- The upstream search loop has no global deadline. If nothing is found,
  manually stop the session. Avoid judging success by the final generic
  console line alone. Look for the reported mouse coordinates.

Original upstream Docker instructions in README.md describe the published
environment. This local build instead uses ROS Humble, Gazebo Garden,
the WSL CrazySim source and a CPU-only PyTorch installation.


## Viewer trials on this laptop

Both flights used the original mouse request, map, 2.4 m takeoff target,
Mellinger controller and wall scan. The original scene archive was extracted
under .local/simulation_files. No detected mouse cluster was reported.
The controller issued no landing command during either altitude loss.
The operator stopped the container after the failed searches.

| Camera / inference size | Result | Evidence under .local |
|---|---|---|
| 20 Hz / 640 | Lost altitude during the scan, estimator reset repeatedly | flight2.log and flight2-poses.log |
| 2 Hz / 320 | Uploaded 23 trajectory pieces, fell during the wall scan | flight3.log and flight3-poses.log |

Pose columns are elapsed wall seconds since sampling started, x, y, z in
metres and quaternion z. They are ROS estimates, not independent ground truth.
The second configuration uses a lower GUI and detector scheduling priority.
Its camera still produces 324 x 324 frames. Reducing the requested rate
can reduce detection opportunities. To repeat the higher-rate settings:

    UAV_CAMERA_HZ=20 UAV_IMAGE_SIZE=640 bash run_simulation/mouse_viewer.sh

During the second run Gazebo reported 21.49 simulated seconds after 161.37
wall seconds. Firmware emitted Kalman prediction-rate warnings. The first
semantic search call received no clustered candidates and returned immediately.
Test synchronized flight timing and a fixed hover before attributing failure
to a model. The setup is experimental and has not completed the mission.

The local container is required. Do not remove it. It holds the compiled
firmware, Python OctoMap bindings, CrazySim-compatible cflib source at
/work/radio, ROS overlay and Gazebo plugin. The build_runtime script only
rebuilds the firmware, plugin and ROS server inside that prepared container.

## Synchronized flight trials

Run these from the project root in WSL with Docker Desktop and WSLg available.
Each run starts the viewer, uses the dedicated UDP simulator and stops the
container at exit. The last trial runs YOLO. None of the three requires Qwen.

    bash run_simulation/mouse_viewer.sh hover
    bash run_simulation/mouse_viewer.sh rotate
    bash run_simulation/mouse_viewer.sh trajectory

Omit the trial argument for the original mouse mission. Synchronization defaults
to on. These stability trials do not verify mission completion or object recognition.
Do not recreate the container without rebuilding the simulator-specific clock
with run_simulation/build_clock.py inside it. The build script patches the
container copy only. The upstream checkout mounted at /sim is read-only.

The original real-time FreeRTOS timer advanced while rendering slowed Gazebo.
The replacement gates the firmware tick against Gazebo simulation time and
bounds the allowed lead of physics over the acknowledged firmware tick.
Gazebo now requests 1 ms steps at up to 0.5 times wall speed. The original
mission waits on the shared clock for flight commands and trajectory timing.
The tests use the independent Gazebo odometry timestamps. The simulator still
runs slowly. The timing changes were tested together, so the contribution of
each change has not been isolated.

### Measured results

The baseline passed 3.62 m during takeoff and the test stopped at the hover
check. With synchronization, all three trials reached the ground after the
landing command. The highest measured absolute altitude errors between
takeoff and landing were 1.58 cm, 1.66 cm and 2.71 cm respectively.
The rotation trial ended 0.12 degrees from its requested yaw. The straight
trajectory ended 2.5 mm from its requested horizontal endpoint.
The detector published 37 messages during the airborne evaluation interval.
A message may contain no objects. These are individual runs.

The automated check uses a 10 cm altitude tolerance after takeoff, 10 cm
endpoint tolerance, 8 degree heading tolerance, final height below 6 cm
after a landing command and a maximum 0.5 s gap in simulated samples.
It checks that camera and detector messages advanced where required.
Logs and chart are local to this checkout.

    python3 -m evaluation.check_stability .local/hover_raw.csv .local/hover_sync.csv .local/rotation.csv .local/trajectory.csv

The YOLO shutdown callback raised an error after the trajectory landed.
A separate clean shutdown test passed after changing signal handling.
The full mouse search and long wall-following trajectories remain unverified
with this clock.
