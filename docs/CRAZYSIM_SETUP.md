# CrazySim setup

CrazyTask's default simulator is now CrazySim SITL. The `mock` simulator is available only when selected explicitly with `--simulator mock`.

## What the live adapter connects to

- CrazySim's Crazyflie firmware via cflib at `udp://127.0.0.1:19850`.
- The Crazyflie's `stateEstimate.x/y/z` logs for real simulated position feedback.
- High-level commander takeoff, waypoint, return-home, and landing commands.
- A local HTTP camera relay URL which must return one JPEG/PNG image per GET. The current CrazySim MuJoCo camera is transported through its AI-Deck CPX bridge; CrazyTask needs this relay to make the frame available to the cloud Perception Agent.

CrazySim runs its modified Crazyflie firmware in SITL with a MuJoCo backend. Do not flash that modified firmware to a physical drone.

## Install CrazySim

CrazySim is installed in Ubuntu WSL at `/home/babana/projects/CrazySim` on this machine. CrazyTask's Python environment is `/home/babana/projects/CrazyTask-env`. The current verified launch and test commands are in [Testing CrazyTask](TESTING.md). The steps below describe a fresh installation.

In Ubuntu/WSL, follow the current official repository instructions:

1. Install Git, CMake, a C/C++ build toolchain, and Python 3.11 or newer:

   ```bash
   sudo apt update
   sudo apt install -y git cmake build-essential python3 python3-venv python3-pip
   ```
2. Clone CrazySim recursively so its required submodules are present:

   ```bash
   git clone https://github.com/gtfactslab/CrazySim.git --recursive
   cd CrazySim
   ```

3. Install CrazySim's firmware build requirements and build its SITL firmware:

   ```bash
   cd crazyflie-firmware
   python3 -m venv ../.venv
   source ../.venv/bin/activate
   python -m pip install --upgrade pip Jinja2 mujoco numpy
   mkdir -p sitl_make/build
   cd sitl_make/build
   cmake ..
   make all
   cd ../../..
   ```

4. For MuJoCo, install its Python dependencies and initialize the `drone-models` submodule. For a basic flight/telemetry session, start one drone from the CrazySim repository:

   ```bash
   git submodule update --init tools/crazyflie-simulation/simulator_files/mujoco/drone-models
   ```

   Start one drone from the CrazySim repository:

   ```bash
   bash tools/crazyflie-simulation/simulator_files/mujoco/launch/sitl_singleagent.sh -m cf2x_T350 -x 0 -y 0 -s scene_obstacles.xml
   ```

   For the camera-enabled session, start `tools/crazyflie-simulation/simulator_files/mujoco/launch/sitl_camera.sh -s scene_obstacles.xml` as described in CrazySim's current README. Use that camera-enabled session in place of the basic launch above.

5. Start a camera relay that serves the latest AI-Deck frame at an HTTP URL such as `http://127.0.0.1:8090/frame.jpg`. CrazySim supplies the CPX camera stream and its `fpv.py` example, but it does not itself expose this HTTP endpoint; the relay is an additional integration step.

Official CrazySim instructions: <https://github.com/gtfactslab/CrazySim>

## Install CrazyTask dependencies

From the CrazyTask directory in a Python environment that can reach the SITL UDP port:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[simulator]'
```

On Windows PowerShell, activate with `\.venv\Scripts\Activate.ps1`; the CrazySim process still needs to run in Linux/WSL and the host-to-WSL UDP route must be reachable. The cflib optional dependency is installed from Bitcraze's source repository because CrazySim requires its SITL UDP driver.

## Configure the cloud agents

Copy `.env.example` to `.env` and fill in the values. The CLI loads this project-root file without overriding variables already set in the shell. Keep `.env` private; it is excluded from Git. The planner endpoint must translate the request into a JSON action matching `docs/PLANNER_ADAPTER_CONTRACT.md`; the perception endpoint must accept the image data URI and follow `docs/PERCEPTION_ADAPTER_CONTRACT.md`. These are provider adapter contracts, not credentials or a vendor-ready API URL; provider-specific APIs may need a small translation service.

Set these simulator values to match your room/scene:

- `CRAZYSIM_URI`: SITL URI, normally `udp://127.0.0.1:19850`.
- `CRAZYSIM_HOME`: home XYZ in metres.
- `CRAZYSIM_TARGETS_JSON`: optional named object/landmark XYZ coordinates. This gives the planner a scene map; it does not count as visual confirmation.
- `CRAZYSIM_CAMERA_URL`: required frame endpoint for visual perception.

Set the planner and perception URL, API key, and model variables documented in `.env.example`.

## Start a live run

First start CrazySim, the camera relay, and the two cloud endpoints. Then run:

```powershell
crazytask --simulator crazysim --planner-provider http --perception-provider http --mission "Find the MedKit, inspect it, and return Home."
```

On Linux/WSL, use the same command after activating the environment. Missing cflib, missing CrazySim telemetry, missing camera frames, or unavailable providers produce an explicit error; there is no automatic mock fallback.

For local harness-only work, explicitly choose mock components:

```powershell
crazytask --simulator mock --planner-provider mock --perception-provider mock
```

The mock mode is not a CrazySim demonstration and must not be reported as a simulator result.

## Integrated CrazyTask launcher

CrazyTask now provides `python -m crazytask.launch_simulator` and a direct UDP camera relay.
See [Testing CrazyTask](TESTING.md) for the tested WSL environment, startup sequence,
cloud/local model configuration, and measured diagnostic commands.
