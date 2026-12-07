# Testing CrazyTask

## Which checks actually fly?

| Check | Uses CrazySim? | Moves a drone? |
| --- | --- | --- |
| `python -m unittest discover -s tests -v` | No | No. It uses mocks and patched network calls. |
| `python -m crazytask.operator_console --simulator mock` | No | Only the mock state changes. |
| `python -m crazytask.diagnostics` in WSL | Yes, if CrazySim is running | No. It reads telemetry. |
| `python -m crazytask.diagnostics --fly` in WSL | Yes, if CrazySim is running | Yes. It commands takeoff, a waypoint, return, and landing. |
| `python -m crazytask.operator_console --simulator crazysim` in WSL | Yes, if CrazySim and an LLM are reachable | Yes, for each approved command. |

The 18 unit tests do **not** start CrazySim. A passing unit suite does not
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

The broader software suite currently has 18 passing checks, grouped in
`test_mission_and_safety.py`, `test_agent_loop.py`, `test_runtime.py`, and
`test_operator_console.py`. See the [codebase guide](CODEBASE_GUIDE.md) for
what each group verifies.

## Live simulator flight check

Run the project inside the same Ubuntu WSL distribution as CrazySim. The simulator
listens on Ubuntu's loopback address at `udp://127.0.0.1:19850`. The source remains
in the Windows project folder and is exposed to Ubuntu under `/mnt/c`.

```bash
cd /mnt/c/Users/Hp/Documents/Codex/2026-12-05/he/outputs/CrazyTask
source ~/projects/CrazyTask-env/bin/activate
python -m crazytask.launch_simulator --no-camera
```

Keep that terminal open, then activate the same environment in a second Ubuntu
terminal in the project folder. The launcher uses the existing CrazySim checkout,
enables its camera, starts the image relay, and writes component logs to `results/`.
Use `--viewer --no-camera` to request a visible drone window, though the viewer
may slow the simulator on this machine. Close an existing single-drone instance
before using this launcher because both use the same ports.

```bash
python -m crazytask.diagnostics
python -m crazytask.diagnostics --fly --output results/my-live-flight.json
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
python -m crazytask.diagnostics --fly --waypoint-distance 0.2 --move-speed 0.05 --settle-seconds 3 --output results/gentle-live-flight.json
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
python -m crazytask.diagnostics --fly --hover-only --settle-seconds 3 --output results/hover-only.json
```

Inspect `after_settle` and the landing step in that JSON. A stable hover and
landing are prerequisites for another waypoint trial.

On December 7, 2026, a fresh headless CrazySim instance passed the telemetry
check. The subsequent live flight check **failed at takeoff**: altitude remained
near 0.02 m for 25 seconds, motor output stayed at zero, and no waypoint command
was reached. The measured [live flight result](../evaluation/evidence/2026-12-07/live-takeoff-failure.json)
records this failure. The simulator control path therefore still needs repair.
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

