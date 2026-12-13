# Testing CrazyTask

## Flight-control campaign (December 12, 2026)

Run control trials **without a model** first. In WSL, from the project folder
with `~/projects/CrazyTask-env` activated, start a fresh simulator for each
trial in terminal 1:

```bash
python -m crazytask.launch_simulator --viewer --no-camera --physics-dt 0.002 --pin-cores
```

The 640 × 400 CrazyTask window shows the drone's motion and altitude. Here
`--no-camera` only disables the simulated drone's camera image stream; it does
not disable the viewer. In terminal 2, use the T350 controller profile and
select one maneuver:

```bash
taskset -c 4 python -m crazytask.control_trials hover --t350-stable
taskset -c 4 python -m crazytask.control_trials straight --t350-stable
taskset -c 4 python -m crazytask.control_trials lateral --t350-stable
taskset -c 4 python -m crazytask.control_trials reversal --t350-stable
taskset -c 4 python -m crazytask.control_trials square --t350-stable
taskset -c 4 python -m crazytask.control_trials circle --t350-stable
```

Restart terminal 1's simulator between commands, especially after any fall or
locked state. Each trial saves measured pose, attitude, controller thrust,
individual motor outputs, minimum prelanding altitude, and any failure to a
JSON file under `results/`. Every route includes takeoff, a hover, and landing.
The circle consists of 16 short segments. Requested movement speed defaults to
0.10 m/s; it sets trajectory duration and does not cap measured speed.
On this 8-core WSL setup, `taskset -c 4` gives the flight-test client a core
separate from the firmware, physics, relay, and viewer drawing processes.

The six initial fresh-instance trials without the viewer each passed once. Their lowest
recorded altitude after takeoff and before landing was 0.496 m across the six
runs; no run reported a tumble or lock. These are initial simulator results,
not a guarantee across all routes, speeds, scenes, or computer loads. The
square and circle had failed before the yaw-gain change. Opposing motor pairs
alternated between near-zero and saturation in the failing square trace, which
supports yaw-controller saturation as the immediate in-flight failure mode.
At the original 0.001 s physics step, the firmware connection also timed out
or logged a receive-queue assertion. The 0.002 s step changes the simulator's
sensor update rate, so record it when comparing results.

With the viewer enabled, a separate 16-segment circle passed and landed using
the commands above. An earlier visible circle attempt timed out at waypoint 14
without losing altitude, and another visible attempt encountered stale
telemetry during takeoff. Viewer-enabled success therefore has less evidence
than the headless campaign; repeat runs before claiming a reliability rate.

To test model inference and the camera under the same flight profile, start:

```bash
python -m crazytask.launch_simulator --viewer --scene missions/smolvlm_scene.xml --camera-fps 1 --physics-dt 0.002 --pin-cores
```

Then, in another WSL terminal:

```bash
taskset -c 4 python -m crazytask.smolvlm_trial --t350-stable --record-trace --output results/control-smolvlm-visible.json
```

This visible MedKit trial passed with guardrails enabled. The current trial still
uses a fixed 0.35 m approach waypoint; SmolVLM identifies the marker and
chooses the bounded mission stage. It does not demonstrate general visual
distance estimation or arbitrary natural-language flight. See
`evaluation/evidence/2026-12-12/control-campaign.md` for the measured summary.

### Bounded MedKit search (experimental)

The separate search trial places the MedKit at a chosen location, including
outside the drone camera's initial view. Generate a scene in the project folder:

```bash
python -m crazytask.medkit_scene left --output results/medkit-left.xml
```

`center`, `right`, and `random --seed 4` are also available. The adjacent
`.truth.json` records the actual location for evaluation; the agent does not
read it. Start a fresh visible simulator in terminal 1:

```bash
python -m crazytask.launch_simulator --viewer --scene results/medkit-left.xml --camera-fps 1 --physics-dt 0.002 --pin-cores
```

In terminal 2, with the same virtual environment active:

```bash
taskset -c 4 python -m crazytask.medkit_search_trial --output results/medkit-search-left.json
```

The trial first rotates to scan, asks SmolVLM whether the white-cross marker is
visible, estimates bearing from its image position, and combines that with the
simulated forward range sensor to estimate the target location. A local planner
then requests short approach and orbit waypoints inside its configured flight
region. Its orbit radius is presently a fixed conservative value, **not** a
size estimate from SmolVLM. The VLM does not command motor power or choose
each waypoint. The search is a finite scan, not a complete map or obstacle
avoidance system. Keep the scene free of other obstacles for this trial.
The orbit keeps one heading during translation; it does not keep the MedKit
centered in the camera through the whole circle. The harness skips camera
requests during those telemetry-only movements.

The estimated center and the true center can differ because the range ray may
hit an edge of the box while the camera sees the marker nearer its center.
Compare `estimated_target_xy` in the run JSON with the scene's `.truth.json`.
Use the recorded `flight_trace`, `controller_trace`, and action events to check
whether the orbit completed without altitude loss. A failed run may still
return and land during recovery; inspect the run `status`, not just the landing.
The final inspection camera frame is saved beside the JSON as `.inspect.jpg`
when the run reaches that phase.

Landing now commands a five-second descent to 0.025 m before stopping the
motors. One visible landing test stopped the motor near 0.025 m rather than
cutting it at 0.12 m; this does not yet establish repeated reliability.

In the December 13 left-target trials, the VLM plus camera and range sensor
found the initially off-camera MedKit. One steady-heading run completed all 16
orbit waypoints with a minimum in-flight altitude of 0.498 m, then failed its
inspection check because the phase transition had no image. That transition
was corrected. A later repeat fell during approach while the firmware was
still holding its preceding waypoint. This is an unresolved flight stability
failure; the complete search-inspect-return mission has **not** passed yet.
The firmware log from that run repeatedly reported `Kalman prediction rate off`
and also reported the stabilizer loop rate off. This points to simulator/firmware
timing as a contributor, though it does not by itself prove the precise cause
of the fall. Keep the run JSON, simulator process logs, and viewer recording
when investigating controller timing.

The separate operator console can let SmolVLM read a **distance you state** in
the command. Start the no-camera simulator shown at the beginning of this
section, then launch this from terminal 2:

```bash
taskset -c 4 python -m crazytask.operator_console --simulator crazysim --provider smolvlm --t350-stable
```

For example, enter `take off to 0.5 meters`, `fly a circle of radius 0.35 m`,
then `land`. In one live run on December 12, SmolVLM extracted the 0.35 m radius,
the local controller completed all 16 circle waypoints, and landing completed.
The number came from the operator's words, not an image-based distance estimate.

## Which checks actually fly?

| Check | Uses CrazySim? | Moves a drone? |
| --- | --- | --- |
| `python -m unittest discover -s tests -v` | No | No. It uses mocks and patched network calls. |
| `python -m crazytask.operator_console --simulator mock` | No | Only the mock state changes. |
| `python -m crazytask.diagnostics` in WSL | Yes, if CrazySim is running | No. It reads telemetry. |
| `python -m crazytask.diagnostics --fly` in WSL | Yes, if CrazySim is running | Yes. It commands takeoff, a waypoint, return, and landing. |
| `python -m crazytask.operator_console --simulator crazysim` in WSL | Yes, if CrazySim and an LLM are reachable | Yes, for each approved command. |

The 23 unit tests do **not** start CrazySim and have no drone window. A passing unit suite does not
establish that the drone can fly. The real flight check is separate because it
requires the WSL simulator, consumes time, and can fail for physics or firmware
reasons that a mock cannot represent.

## Supervised LLM command test

For an initial text-only LLM check, run the interactive console on Windows where
Ollama is listening. It defaults to the deterministic mock drone and requires no
camera or vision model:

```powershell
$env:PYTHONPATH='src'
$env:CRAZYTASK_PLANNER_URL='http://127.0.0.1:11434/v1/chat/completions'
$env:CRAZYTASK_PLANNER_MODEL='llama3:latest'
$env:CRAZYTASK_PLANNER_API_FORMAT='chat'
python -m crazytask.operator_console --simulator mock
```

Type `take off to 0.5 meters`, `move right by 0.4 meters`, `status`,
`return home`, and `land` one at a time. The console prints the LLM reply and
the controller's actual execution result separately. Directions use a fixed
world frame: right +x, forward +y. `status` uses telemetry without an LLM call.
The local safety gate rejects commands outside its limits. `exit` attempts
return-home and landing if airborne. Use `--simulator crazysim` only when the
simulator and model endpoint are reachable from the same WSL runtime.

On December 7, 2026, `llama3:latest` returned a valid JSON takeoff action.
In the interactive mock run it proposed and executed takeoff to 0.5 m and a
rightward move of 0.4 m; subsequent mock telemetry was `(0.4, 0.0, 0.5)`.
This verifies one local text LLM control path through the safety gate and mock
backend. It does not establish a stable CrazySim flight or visual perception.

The broader software suite currently has 23 passing checks, including
`test_control_trials.py` and `test_medkit_approach.py`. See the
[codebase guide](CODEBASE_GUIDE.md) for
what each group verifies.

## Live simulator flight check

### Reproduce the visible MedKit hover on WSL

From the project folder in Ubuntu, activate the CrazyTask environment and run:

```bash
python -m crazytask.launch_simulator --viewer --camera-fps 2 --scene missions/smolvlm_scene.xml --physics-dt 0.002 --pin-cores
```

Keep that window open. In a second Ubuntu terminal in the same folder and
environment, run the settings used for the 37.9 g T350 simulation:

```bash
export CRAZYSIM_CONTROLLER=2 CRAZYSIM_MASS_KG=0.0379
taskset -c 4 python -m crazytask.diagnostics --fly --t350-stable --hover-only --settle-seconds 15
```

The WSL window displays the simulated body position and height. Its renderer receives pose
updates from the running physics process. The diagnostic independently samples
the firmware position estimate throughout the hover and checks that it stays
within 0.15 m of the requested position. To capture the first ground and airborne
frames, set `CRAZYTASK_VIEWER_CAPTURES` to an absolute output directory in the
launcher terminal before starting the simulator.

For an independent SmolVLM trial, restart the simulator with the same launcher
command and run this from the terminal with the controller settings:

```bash
taskset -c 4 python -m crazytask.smolvlm_trial --t350-stable --output results/visible-smolvlm-test.json
```

### Other connection and flight checks

For the straight-on MedKit clearance experiment, launch the supplied
`missions/smolvlm_scene.xml` scene and run the following in the flight terminal:

```bash
taskset -c 4 python -m crazytask.diagnostics --fly --medkit-approach --t350-stable
```

The forward range sensor measures the first surface along its ray. This test
assumes the drone faces the unobstructed panel along +X. It aims for a 0.30 m
sensor-to-surface distance and accepts a three-second hold within 0.05 m of
that distance at a measured speed of at most 0.05 m/s. The camera and SmolVLM
are optional for this deterministic flight.

Run the project inside the same Ubuntu WSL distribution as CrazySim. The simulator
listens on Ubuntu's loopback address at `udp://127.0.0.1:19850`. The source remains
in the Windows project folder and is exposed to Ubuntu under `/mnt/c`.

```bash
cd /mnt/c/Users/Hp/Documents/Codex/2026-12-05/he/outputs/CrazyTask
source ~/projects/CrazyTask-env/bin/activate
python -m crazytask.launch_simulator --viewer --no-camera --physics-dt 0.002 --pin-cores
```

Keep that terminal open, then activate the same environment in a second Ubuntu
terminal in the project folder. The launcher uses the existing CrazySim checkout,
opens a live drone window, starts the image relay, and writes component logs to
`results/`. `--no-camera` disables camera images for this telemetry-only check;
the viewer remains visible. Close an existing single-drone instance
before using this launcher because both use the same ports.

```bash
python -m crazytask.diagnostics
taskset -c 4 python -m crazytask.diagnostics --fly --t350-stable --output results/my-live-flight.json
```

The first command checks position telemetry. The flight check takes off to 0.5 m,
moves to a waypoint 0.5 m from home, returns, and lands. Run it in the empty scene.
It saves estimator positions, per-command durations, waypoint error, and failures
to a unique JSON file in `results/`. These measurements describe the scripted
control connection. Agent mission evaluation follows once the camera and models
are configured. Arrival requires a 0.10 m waypoint tolerance held continuously for one second.
The default movement speed is 0.2 m/s. Restart the simulator after a crash or locked
flight state before collecting another independent trial.

If takeoff succeeds but the 0.5 m waypoint causes a crash, stop and restart
the simulator before a separate, gentler trial:

```bash
taskset -c 4 python -m crazytask.diagnostics --fly --t350-stable --waypoint-distance 0.2 --move-speed 0.05 --settle-seconds 3 --output results/gentle-live-flight.json
```

The recorded distance, speed, and pause make the two trials comparable. A
successful shorter trial would establish only that this smaller maneuver works;
it would not establish that the original route is stable.

The gentle trial on December 7 reached 0.57 m at takeoff, but after the
three-second pause its next waypoint was rejected as more than 2 m from the
measured pose. No horizontal command was sent. The original diagnostic did not
record that pre-waypoint pose, so the size and direction of the drift are not
known from this run. The [gentle trial record](../evaluation/evidence/2026-12-07/live-gentle-rejection.json)
also shows a successful recovery landing. The diagnostic now records the pose
after the pause and at every safety rejection.

To isolate whether the drone can hold a hover without any horizontal command,
restart the simulator and run this first:

```bash
taskset -c 4 python -m crazytask.diagnostics --fly --t350-stable --hover-only --settle-seconds 3 --output results/hover-only.json
```

Inspect `after_settle` and the landing step in that JSON. A stable hover and
landing are prerequisites for another waypoint trial.

On December 7, 2026, a fresh headless CrazySim instance passed the telemetry
check. The subsequent live flight check **failed at takeoff**: altitude remained
near 0.02 m for 25 seconds, motor output stayed at zero, and no waypoint command
was reached. The measured [live flight result](../evaluation/evidence/2026-12-07/live-takeoff-failure.json)
records this historical failure. The December 12 control campaign above uses
revised simulator timing and controller gains and should be used for current
flight checks.
Another live run reached 0.52 m after takeoff, then crashed during the 0.5 m
horizontal move. Its [flight record](../evaluation/evidence/2026-12-07/live-waypoint-crash.json)
shows the vehicle at approximately `(0.29, -0.07, -0.14)` m when the simulator
reported a crash/lock. The safer short-distance command above has not yet been
verified in a live run.

Another hover-only attempt failed at takeoff with zero motor output; its
[record](../evaluation/evidence/2026-12-07/live-hover-attempt.json) does not
measure hover stability.

## Camera

`python -m crazytask.camera_relay` receives CrazySim's raw UDP camera frames on
port 5200 and serves JPEG images at `http://127.0.0.1:8090/frame.jpg`. Install the
`camera` extra to supply Pillow. Launch `crazysim.py` with `--camera` and use this
relay as its frame receiver. The upstream `sitl_camera.sh` starts a CPX receiver
on the same frame port. Stop that receiver before using the direct UDP relay.
The relay returns HTTP 503 when a frame is missing or older than two seconds.

The combined launcher configures the installed renderer's frame port explicitly
as 5200. Its camera stream is grayscale and currently uses 324 by 244 pixels.

## Two model roles

Copy `.env.example` to `.env` in the project root and configure each role. Existing
environment variables override the file. `generic` preserves the documented
CrazyTask HTTP contracts. `chat` sends OpenAI-compatible chat-completions requests
with JSON output and image content for the perception role.

For local Ollama, the full endpoint is
`http://127.0.0.1:11434/v1/chat/completions`. The planner and perception settings
can point to separate local/cloud servers. A Windows-hosted Ollama server must be
reachable from Ubuntu at the configured address.

```dotenv
CRAZYTASK_PLANNER_API_FORMAT=chat
CRAZYTASK_PLANNER_URL=http://127.0.0.1:11434/v1/chat/completions
CRAZYTASK_PLANNER_MODEL=your-installed-planner-model
CRAZYTASK_PERCEPTION_API_FORMAT=chat
CRAZYTASK_PERCEPTION_URL=http://127.0.0.1:11434/v1/chat/completions
CRAZYTASK_PERCEPTION_MODEL=your-installed-vision-model
```

Start with a capable planner and a smaller vision model for simple marker
identification. Upgrade perception if visual recognition proves the bottleneck.
The planner must return the documented action JSON. The vision model must accept
images and return the scene schema. Provider compatibility requires a real request
check after selecting the models.

Candidate starting models are Qwen3-4B for local planning and Qwen3-VL-2B-Instruct
for local vision, using a quantized runtime. On this computer's 16 GB RAM and
integrated graphics, benchmark latency before flying with both. A cloud planner
such as a hosted Qwen3-32B can provide a stronger planning option, with a smaller
Qwen3-VL model for simple marker recognition. Model names at each endpoint must
match the provider's catalog. These candidates have not been benchmarked here.

Model documentation is available in the [Qwen3 repository](https://github.com/QwenLM/Qwen3)
and [Qwen3-VL repository](https://github.com/QwenLM/Qwen3-VL). Local serving details
are in [Ollama's compatibility documentation](https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx).

```bash
python -m crazytask --output results/agent-run.json
python -m unittest discover -s tests -v
```

## Reading the code and extending it

1. `cli.py` loads configuration and connects selected providers and simulator.
2. `core/models.py` defines the mission, observation, scene, action, and event data.
3. `agents/` exposes one perception call and one planner call per iteration.
4. `harness/agent_run.py` owns budgets, feedback history, terminal status, and recovery.
5. `safety/guardrails.py` checks flight state, arguments, bounds, and landing location.
6. `tools/crazyflie_tools.py` forwards permitted actions and observations to a backend.
7. `simulators/crazysim_adapter.py` turns those actions into cflib commands and checks
   fresh estimator telemetry. `camera_relay.py` bridges the separate image stream.
8. `providers/transport.py` handles local/cloud request formatting. Role providers
   validate the returned scene/action objects before the harness consumes them.

A future VLA can receive the image through `PerceptionSnapshot.observation` and
implement the planner interface if it outputs the existing high-level actions.
A VLA that outputs motor commands or continuous control needs a dedicated controller,
timing model, and validation strategy. Define that integration after selecting a VLA.

Camera failures, stale telemetry, malformed responses, timeouts, rejected actions,
and unsuccessful recovery should appear in the event trace. The present recovery
depends on the Python process and live simulator link. An independent watchdog
and obstacle-aware recovery remain future work.

For graded results, prepare development and held-out scenes, record every trial,
and score inspection and home landing against simulator evidence. The current
agent confirmation flag is provider-derived. The scripted diagnostics provide
an initial reproducible control measurement before that evaluation is implemented.

