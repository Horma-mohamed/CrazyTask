# CrazyTask codebase guide

This guide is for a Python developer who understands agents and LLMs but is new to simulator-connected Python projects. Read from the device boundary upward to the agent loop.

## 1. Processes and roles

CrazyTask is a Python application. CrazySim is a separate Software-in-the-Loop (SITL) process that simulates a Crazyflie. Python connects through Bitcraze `cflib`. A separate camera relay serves recent simulator frames as HTTP images. LLMs are HTTP services, local or hosted.

The mission has two reasoning roles. **Perception** interprets an image and telemetry as a structured scene report. **Planning** chooses one high-level action using the mission, scene report, and history. A local safety gate validates the action before the tool layer sends it to the simulator. The LLM does not send motor commands.

The supervised command console is a second workflow. The operator types one instruction at a time. A text LLM proposes at most one flight action. The console uses telemetry but no camera, so it can test command interpretation without a vision model.

## 2. Python package layout

`pyproject.toml` defines the package and `crazytask` command. Python modules live under `src/crazytask/`, the standard `src` layout. An editable installation makes these modules importable. For a quick Windows run from the project folder, set `PYTHONPATH=src`. In WSL, activate the existing `~/projects/CrazyTask-env` environment.

Entry points: `python -m crazytask` runs a mission; `python -m crazytask.operator_console` starts conversation; `python -m crazytask.launch_simulator` starts CrazySim and camera relay; `python -m crazytask.diagnostics` checks the simulator link without a model. `tests/` contains software checks, `evaluation/` contains measurement scripts and evidence, and `results/` holds local output.

## 3. Data contracts

Read `core/models.py` first. `Mission` holds goal, target, home label, and budgets. `Observation` holds simulator telemetry, target state, and an optional image URI. `PerceptionSnapshot` is the vision model's structured interpretation. `ProposedAction` carries an allowlisted `ActionName`, arguments, and note. `RunEvent` and `RunResult` record what actually happened.

These dataclasses connect modules. An `Observation` is simulator evidence; a `PerceptionSnapshot` is an inference that may be wrong. The planner returns a proposal and cannot call the drone adapter itself.

## 4. Simulator, camera, and tool boundary

`simulators/base.py` defines the backend interface. `simulators/crazysim_adapter.py` implements it with `cflib`: connect to the simulator URI, subscribe to estimator telemetry, issue high-level commander actions, and wait for position conditions. `camera_relay.py` turns CrazySim's UDP image feed into an HTTP JPEG endpoint. The relay reports missing or stale frames.

`simulators/mock_simulator.py` implements the same interface using immediate deterministic state changes. It verifies Python control flow, not physical stability or visual recognition. `tools/crazyflie_tools.py` is the small facade used by both mission harness and command console.

## 5. Model providers

`providers/http_planner.py` sends mission, scene, recent history, and action schema to a text LLM, then parses one `ProposedAction`. `providers/http_perception.py` sends an image and telemetry to a vision model and validates its scene report. `providers/transport.py` supports generic JSON and OpenAI-compatible chat endpoints, including local Ollama. `mock_planner.py` and `mock_perception.py` are deterministic test doubles.

`providers/operator_llm.py` interprets one conversational command into a reply and zero or one flight action. Its prompt defines a fixed world frame: right is +x, forward is +y. These are **not** body-relative directions. For a requested displacement it adds the distance to the current telemetry position. If distance is missing, it should ask the operator. The local safety gate remains the hard limit if the model ignores this instruction.

Provider labels describe roles, not brands. The planner is a text LLM role; perception requires image input. A VLA (vision-language-action model) can combine perception and action selection. It could implement both roles or a future combined provider; it is not automatically perception-only. A VLA producing continuous motor commands needs a separate timed controller and safety design.

## 6. Safety and actions

`safety/guardrails.py` validates each proposal against fresh telemetry. It rejects movement before takeoff, invalid numbers, out-of-bounds waypoints, too-large movement, landing away from home, and premature completion. `tools/crazyflie_tools.py` dispatches approved actions. Provider schema validation checks shape; the safety gate checks flight conditions.

The current gate enforces a rectangular flight envelope and movement limit. It does not implement obstacle avoidance or independently verify that a visual target claim is true. The simulated firmware handles low-level stabilization.

## 7. Mission loop and supervised conversation

`agents/mission_parser.py` checks mission text and budgets. `agents/perception_agent.py` and `planner_agent.py` wrap their providers. `harness/agent_run.py` owns this loop:

1. Read telemetry and a recent image.
2. Ask perception for a structured scene report.
3. Ask planning for one action.
4. Validate, execute if approved, and record the outcome.
5. Repeat until success, failure, or a budget limit.

The planner sees prior results and rejection reasons. On failure the harness attempts return-home and landing without asking a model. That recovery still requires a working simulator link and stable aircraft.

`operator_console.py` runs a smaller loop. It observes telemetry, asks a text LLM for one proposal, validates and executes it, and prints the LLM's words separately from the controller outcome. `status` reads telemetry directly. On exit, it attempts return-home and landing.

## 8. Tests by aspect

From the project folder on Windows:

```powershell
$env:PYTHONPATH='src'
python -m unittest discover -s tests -v
```

`test_mission_and_safety.py` covers mission input and action limits. `test_agent_loop.py` covers decisions, task outcomes, and recovery. `test_runtime.py` covers model transport and sensor faults. `test_operator_console.py` covers LLM command parsing, movement gating, and console recovery. These are software checks. Follow [Testing CrazyTask](TESTING.md) for actual camera and flight behavior.

## 9. Try a local text LLM

On the Windows host running Ollama:

```powershell
$env:PYTHONPATH='src'
$env:CRAZYTASK_PLANNER_URL='http://127.0.0.1:11434/v1/chat/completions'
$env:CRAZYTASK_PLANNER_MODEL='llama3:latest'
$env:CRAZYTASK_PLANNER_API_FORMAT='chat'
python -m crazytask.operator_console --simulator mock
```

Try `take off to 0.5 meters`, `move right by 0.4 meters`, `status`, `return home`, and `land`. The default simulator is mock. For CrazySim, start it in WSL and run with `--simulator crazysim` inside the WSL environment after verifying the LLM endpoint is reachable there. Windows `127.0.0.1` is not always accessible as WSL `127.0.0.1`.

On December 7, 2026, the installed `llama3:latest` and `lumin:latest` advertised text completion only. They can serve the command or planner role, but visual missions still require an image-capable perception provider.

## 10. Interpreting evidence

An HTTP response proves endpoint access. A valid action JSON proves one output contract. A mock run proves Python control flow. Live telemetry proves a simulator connection. A complete live mission requires recorded takeoff, travel, return, and landing. These are separate claims. Current scripted CrazySim trials have not yielded a complete stable route, so a mock run or LLM proposal must not be presented as a completed live mission.

