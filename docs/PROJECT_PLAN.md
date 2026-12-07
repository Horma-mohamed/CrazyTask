# CrazyTask — Detailed Project Plan

## 1. Project definition

**Working title:** CrazyTask — Natural-Language Mission Agent for Crazyflie

**Objective:** Demonstrate two cooperating cloud reasoning agents for a Crazyflie in a 3D simulator: a Perception Agent interprets images and telemetry, and a Mission Planner Agent uses that report to execute a bounded natural-language task through safe discrete actions. The harness handles recovery and evaluation.

**Research/project question:** Can a cloud Perception Agent and a cloud Mission Planner Agent cooperate to complete language-specified search-and-return missions in a Crazyflie simulation with acceptable success rate, action count, and recovery under varied target locations and simple obstacles?

## 2. Scope

### MVP includes

- One Crazyflie model in one compact 3D indoor world.
- One operator, one mission per run, and a finite set of supported mission types.
- Two reasoning agents with separate responsibilities: cloud visual scene interpretation and cloud mission planning/action selection.
- Calls happen between discrete actions; no cloud motor control.
- Local run harness, action schema, bounds checks, timeout, run logs, and deterministic fallback.
- Mission objective: navigate to or search a named landmark/target, inspect/confirm it, and return to home to land.
- Repeatable scenario variations and evaluation runs.

### Explicitly out of scope for the first submission

- Physical drone flight, swarm coordination, grasping, outdoor GPS navigation, unrestricted exploration, free-form code execution, custom model training, and claims of open-world object recognition.
- LLM planner high-frequency stabilization or direct motor/attitude commands.
- Persistent agent memory unless the core run and evaluation are complete.

## 3. Actors and use cases

| Actor | Role |
|---|---|
| Operator | Provides mission text, chooses scenario, starts run, reviews outcome |
| CrazyTask harness | Creates run, constrains actions, calls provider, logs events, handles recovery |
| Perception Agent | Reasons about camera/telemetry and returns scene facts, target estimates, and confidence |
| Mission Planner Agent | Reasons over user goal plus perception report and proposes the next high-level action |
| CrazySim environment | Simulates physics, sensors/camera, obstacles, and world state |
| Evaluator | Aggregates run logs into success, efficiency, and recovery metrics |

### MVP use cases

1. **Visit and return:** “Visit the blue marker, inspect it, and return home.”
2. **Find and return:** Search a bounded sequence of areas for a target marker, confirm it, and return.
3. **Unknown target:** Respond that a requested name is not in the scenario registry; do not take off.
4. **Obstacle response:** Detect a blocked/failed waypoint from observation and attempt a bounded alternate route.
5. **Target absent:** Search within budget, report incomplete, and land safely.
6. **Cloud error/timeout:** Cease model calls and invoke local recovery.
7. **Unsafe action proposal:** Reject it, record why, and request a corrected proposal within retry limits.

## 4. System architecture

The design has a two-agent run loop:

**Mission intake → observe → Perception Agent scene reasoning → Mission Planner Agent task reasoning/action proposal → local safety gate → one simulator action → new observation → repeat.**

The agents use separate prompts/provider interfaces: Perception Agent does not command flight, and Mission Planner does not bypass local safety. The harness owns the run lifecycle; the simulator adapter performs approved actions; the simulator controller stabilizes the vehicle; the run logger supports reproducibility.

See [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) for component contracts and detailed failure handling.

### Source tree and responsibility map

```text
config/                         Safety and run configuration
missions/                       Example mission/scenario definitions
src/crazytask/agents/
  mission_parser.py             Validate and normalize operator request
  perception_agent.py           Reason over image/telemetry via perception provider
  planner_agent.py              Reason over mission and scene report; propose action
src/crazytask/harness/           Run ID, loop, budgets, events, recovery
src/crazytask/safety/            Local deterministic action guardrails
src/crazytask/tools/             Allowlisted Crazyflie-level tool facade
src/crazytask/simulators/        Simulator protocol, mock, CrazySim boundary
src/crazytask/providers/         Separate cloud/mock perception and planner adapters
src/crazytask/core/              Shared missions, observations, actions, results
evaluation/                      Trial runner and metric summaries
results/                         Per-run machine-readable output
media/                           Demo link and screenshots
Assignment report is maintained separately from the public code repository.
docs/                             Detailed plan and design notes
```

The MVP explicitly uses two reasoning agents. They can use two cloud model endpoints or the same model configured with different role prompts and schemas. The mock providers only develop the data handoff and must not be described as reasoning agents in evaluation results.

## 5. Staged implementation roadmap

| Assignment requirement | Current implementation and remaining evidence |
|---|---|
| Data preparation | Example missions and deterministic mock trials exist. Generate synthetic trajectories in CrazySim with scenario IDs, inputs, and simulator outcomes. |
| Model and closed loop | The harness exchanges observations, scene reports, and action proposals with configurable HTTP adapters. Select compatible cloud models and verify a full run. |
| Planning, tool usage, and recovery | The harness dispatches discrete actions and attempts local recovery on supported failure paths. Demonstrate a multi-step flight and a recovery case in CrazySim. |
| Iterative optimization | Optional. Consider a change after the baseline and compare it on the same scenario split. |
| Simulator deployment | The SITL adapter and setup instructions exist. Verify the camera relay, record a simulator mission, and save the demo link or screenshots. |
| Evaluation | The current scripts run deterministic mock scenarios. Add live trial collection and report success, executed actions, and held-out generalization. |

### Stage 0 — Freeze task and environment assumptions

- Confirm operating system, available RAM/CPU, Python version, and whether Linux/WSL is available if required by the selected simulator setup.
- Select a single-agent Crazyflie simulation backend and a minimal 3D world.
- Decide how the environment exposes camera frames, telemetry, and action completion.
- Define a tiny landmark registry and coordinate frame.
- Record dependency versions and installation steps.

**Deliverable:** environment decision record and reproducible setup notes.

**Exit gate:** simulator launches and one script can move a simulated Crazyflie through a short waypoint sequence.

### Stage 1 — Build and inspect the local run harness (started)

- Define typed `Mission`, `Observation`, `ProposedAction`, `RunEvent`, and `RunResult` structures.
- Define provider and simulator interfaces.
- Implement deterministic mock Perception and Planner agents plus a mock simulator for handoff/control-flow development.
- Implement allowlisted action validation, coordinate/altitude bounds, per-action movement limit, step/time budgets, and run event logging.
- Exercise success, action rejection, provider error, target absent, and timeout paths manually as they are implemented.

**Deliverable:** runnable local scaffold with JSON run summary.

**Exit gate:** mock run reaches terminal state and logs each proposed, checked, and executed action.

### Stage 2 — Connect CrazySim and make the world observable

- Implement `CrazySimAdapter` behind the existing simulator interface.
- Map CrazySim state into normalized CrazyTask pose and flight state.
- Implement takeoff, waypoint, inspection/hover, return, and land primitives using the supported Crazyflie interface.
- Capture a camera frame or supported image reference after each completed action and deliver it to PerceptionAgent.
- Confirm coordinate transforms, altitude frame, action completion, and simulator reset behavior.
- Add a deterministic 3D scene with home, target/landmarks, walls, and one or two route obstacles.

**Deliverable:** scripted, non-LLM mission in the 3D world with images and telemetry in the log.

**Exit gate:** repeated reset-and-run works and the same waypoint sequence produces consistent expected outcomes.

### Stage 3 — Integrate the two cloud reasoning agents

- Select a cloud vision model for PerceptionAgent and a cloud LLM planner for MissionPlannerAgent. They may share one vendor/model family, but remain distinct reasoning roles and calls.
- Implement separate provider adapters and response schemas; avoid assuming vendors share an API format.
- Perception input: mission target label, current camera image, pose and action result. Perception output: scene summary, target/obstacle observations, estimate, and confidence.
- Planner input: mission, perception report, current state, history, remaining budget, and allowed tool schema. Planner output: one structured action proposal.
- Set request timeout, bounded retries, request IDs, redacted logs, and credential handling through environment variables.
- Measure latency and cost of both calls; verify the simulator is paused or safely holding position while waiting.

**Deliverable:** two cloud reasoning agents exchange structured reports/actions in the closed loop; local harness validates and executes actions.

**Exit gate:** successful single mission in simulation and graceful failure when either endpoint times out or returns malformed output.

### Stage 4 — Mission parsing and bounded task set

- Support a small grammar or structured mission schema for: target, search region/waypoints, inspection requirement, and return-home requirement.
- Resolve user-facing names to scenario object IDs/coordinates before flight.
- Reject unsupported, ambiguous, or missing target requests before takeoff.
- Keep the Perception Agent responsible for visual grounding and the Mission Planner Agent responsible for next-action selection; use deterministic parsing/validation for hard constraints.

**Deliverable:** varied natural-language paraphrases map to the same bounded mission intent.

**Exit gate:** supported tasks execute; unsupported tasks fail safely without takeoff.

### Stage 5 — Recovery and safety hardening

- Add a local safety gate independent of provider output.
- Enforce map bounds, max altitude, per-action travel distance, max run duration, and max action count.
- Add blocked-route feedback and at most a bounded number of reroutes/retries.
- Define deterministic behavior for target absent, low battery if simulated, localization loss if simulated, provider errors, and action failures.
- Ensure every non-success terminal path attempts the approved safe return/land procedure.
- Log the safety decision and reason for each rejected action.

**Deliverable:** failure-injection scenarios and recovery evidence.

**Exit gate:** no malformed or rejected proposal reaches simulator execution; every run ends in a recorded terminal status.

### Stage 6 — Evaluation and generalization

- Freeze a scenario suite with target coordinates, obstacle layouts, and start poses.
- Divide into development scenarios and held-out evaluation scenarios.
- Run a predeclared number of trials per scenario, ideally at least 20 total if time permits.
- Store each run as machine-readable JSON/CSV with model name/version, prompt/schema version, scenario seed, latency, outcomes, and action log.
- Compute success, steps, completion time, recovery, and held-out generalization.
- Report raw numerator/denominator alongside rates; include failures and limitations.

**Deliverable:** evaluation table, plots if useful, and reproducible trial instructions.

**Exit gate:** every reported number can be regenerated from stored run results.

### Stage 7 — Demonstration, report, and release

- Record a clean end-to-end simulator demonstration with mission prompt, drone view, and final summary visible.
- Include representative success and recovery case screenshots.
- Write setup, run, configuration, provider setup, safety boundaries, results, and limitations in the report.
- Publish code and configuration in a public GitHub repository when ready.
- Submit the report and PR according to the assignment’s naming, location, title, and description requirements.

**Deliverable:** public repository, report, demo URL or screenshots, and submission PR.

## 6. Data and scenario preparation

For a compact project, generate synthetic trajectories from the simulator rather than attempting a large-scale dataset. Each trajectory should contain:

- scenario ID and seed;
- natural-language mission and normalized intent;
- timestamped image/frame reference and telemetry;
- model proposal and parsed action;
- local safety decision;
- simulator action result and next observation;
- run terminal status and cause.

Variation factors: target location, start pose, obstacle placement, target absent/present, paraphrased mission, and selected lighting/camera conditions if available. Use held-out combinations for generalization reporting.

Do not label mock runs as real simulator data or model performance. Mock provider results are harness smoke demonstrations only.

## 7. Evaluation definitions

| Metric | Definition |
|---|---|
| Task success rate | Runs with confirmed target and safe home landing ÷ all valid trials |
| Action efficiency | Mean executed high-level actions among successful runs |
| Completion time | Mean wall-clock and simulated duration; report separately |
| Recovery rate | Failure-injected runs that recover and reach a safe terminal state ÷ failure-injected runs |
| Generalization | Success rate on held-out target/obstacle/start combinations and unseen paraphrases |
| Safety violations | Count of unsafe proposals executed; target is zero |
| Provider reliability | Valid responses and successful completions ÷ provider requests/runs, with latency distribution |

Report task completion separately from safe termination: a safe landing with target unconfirmed is a safe incomplete run, not a task success.

For live scoring, use independent scenario and simulator evidence for target inspection and final home landing. The current harness can accept the perception provider's confirmation, so its status alone is insufficient for the graded success-rate table. Count executed tools from `action_executed` and `action_failed` events and report recovery actions separately. The current `steps` field counts loop iterations, including rejected proposals.

## 8. Technical and operational constraints

- Cloud planner requires network access, provider credentials, and potentially paid usage. No API key is committed to source control.
- Cloud response latency makes discrete action loops suitable; it is not a real-time flight controller.
- The 3D simulator still consumes local CPU, memory, and possibly graphics resources. Cloud inference does not remove simulation/rendering load.
- The provider API may require image resizing/encoding and a provider-specific adapter.
- The simulator interface and camera feed must be validated early; this is the largest integration dependency.
- Initial scope is simulation-only. Any physical Crazyflie flight would need separate hardware, positioning, and supervised test planning.

## 9. Risk register

| Risk | Impact | Mitigation |
|---|---|---|
| Simulator difficult to install/run on available machine | Blocks 3D demo | Test installation and single flight before building perception or cloud-agent features; keep scene small |
| Cloud planner API cannot return constrained action schema | Invalid or brittle actions | Add adapter that parses provider output; enforce local schema and allowlist |
| Camera transport/format incompatibility | Perception Agent cannot interpret the scene | Prototype one image request before completing mission loop; resize frames and log references |
| Model latency or network outage | Flight waits or mission aborts | Discrete actions, hold/hover state, request timeout, deterministic local recovery |
| Plausible but unsafe model action | Collision or invalid state | Independent local bounds/precondition checks and safe fallback |
| Results vary across model versions | Reproducibility loss | Record provider, model/version, prompt/schema, parameters, and timestamp |
| Too broad a task set | Incomplete project | Keep one target search/inspection/return task as the graded MVP |

## 10. Submission checklist

- Public GitHub repository includes environment configuration and execution scripts.
- Report name: `StudentID-Name-03-Agent-Embodied.md` or `.pdf`.
- Report includes demo video link or embedded screenshots.
- Report includes task success-rate table and actual trial counts.
- Submit to `03-Agent-Embodied/submissions/`.
- PR title: `[作业03-Agent] StudentID Name - Embodied Agent System`.
- PR description includes the demonstration video link and public GitHub repository link.

