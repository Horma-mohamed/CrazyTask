# CrazyTask System Design

## Scope

CrazyTask is a two-agent system for a Crazyflie in a 3D simulator. A cloud Perception Agent reasons about the latest image and telemetry. A separate cloud Mission Planner Agent reasons over the operator's goal and the scene report, then proposes one high-level action. The local harness decides whether that proposal may execute.

## Runtime boundary

```mermaid
flowchart LR
    U[Operator] --> M[MissionParser]
    M --> H[Run harness]
    H --> T[CrazyflieTools]
    T --> S[3D simulator]
    S --> O[Camera + telemetry + action result]
    O --> P[PerceptionAgent<br/>cloud visual reasoning]
    P --> R[Structured scene report]
    R --> L[Mission PlannerAgent<br/>cloud task reasoning]
    L --> G[Safety guardrails]
    G -->|approved| T
    G -->|rejected| L
    H --> E[Run log and result]
    T --> E
```

This intentionally has two reasoning agents, with separate provider calls and output schemas. The mock providers only simulate their handoff; they do not demonstrate model reasoning.

## Responsibilities

### Operator and mission intake

- Accept one bounded task, such as finding a named simulator landmark and returning home.
- Resolve named objects/locations from the scenario registry.
- Reject unclear or unsupported tasks before takeoff.
- Set per-run action and wall-clock budgets.

### Run harness

- Assign a run ID and create isolated run state.
- Call the LLM planner once per observation/action cycle.
- Enforce timeouts, action limits, schema checks, and terminal conditions.
- Record proposals, approvals/rejections, observations, action results, and final status.
- Trigger deterministic local recovery on provider failure or run termination.

### PlannerAgent and cloud LLM planner

- Input: mission text, PerceptionAgent's structured scene report, current run state, last action result, and the enumerated legal action schema. The planner receives the scene report, not a duplicate camera upload.
- Output: one action name, typed arguments, and an optional short explanation.
- No direct access to simulator internals, files, credentials, or motor controls.
- No high-frequency control. Each response proposes one discrete action; the harness waits for execution and observation before requesting another.

### PerceptionAgent

- Reason over the current camera frame and permitted telemetry.
- Return scene summary, detected landmarks, target visibility/confirmation, estimated target position, and confidence.
- Pass its report to PlannerAgent; it does not issue flight-control actions.
- The mock provider uses scenario metadata only to develop the handoff; it is not learned visual recognition.

### MissionParser

- Validate non-empty mission text and run limits.
- Resolve target and home names from explicit input or scenario configuration.
- Reject unknown or unsupported targets before flight; do not silently guess coordinates.

### Local safety gate

- Allow only registered actions.
- Validate types, coordinate frame, map bounds, altitude, per-step distance, and flight state.
- Enforce action and time budgets independently of the LLM planner.
- Reject malformed or unsafe calls and return the rejection as feedback.
- Handle terminal timeout/provider failure through deterministic safe return/land behavior.

### Simulator adapter

- Hides simulator-specific APIs behind `observe()` and `execute()`.
- Returns normalized observations: pose, airborne state, target/inspection result, camera frame, and action outcome.
- The real adapter will connect to CrazySim; the current mock adapter exists only for early harness development.

## Action schema for the MVP

| Action | Arguments | Preconditions |
|---|---|---|
| `takeoff` | target height | Drone is landed; height in configured envelope |
| `move_to_waypoint` | x, y, z | Airborne; waypoint bounded; move distance bounded |
| `inspect_location` | target name | Airborne; requested target matches active mission |
| `return_home` | none | Airborne; home pose is known |
| `land` | none | Airborne |
| `complete` | none | Target has been confirmed and terminal conditions pass |

The LLM planner never emits motor RPM, torque, attitude loops, or arbitrary code.

## Observation contract

The Perception Agent should receive:

- requested target label;
- current camera image or image reference supported by the selected cloud provider;
- current drone pose, altitude, and action status.

The Mission Planner Agent should receive:

- mission objective and named-landmark registry relevant to the task;
- PerceptionAgent's structured report and confidence;
- current drone state, last action outcome, and remaining step/time budget;
- JSON schema for the single next action.

Do not include secrets or unrelated history in model context. The planner receives the perception report rather than uploading the same image to both agents. The current mock environment has no real rendered image; image transport is a required integration milestone.

## Failure and recovery policy

1. **Invalid LLM planner response:** reject, send a concise format error, and allow a bounded retry.
2. **Unsafe action:** reject locally; never execute it. If repeated or budget is exhausted, stop the run and recover.
3. **Simulator action failure:** report failure in the next observation; permit one retry or alternate waypoint.
4. **Cloud timeout/outage:** stop querying the LLM planner; run local safe-return/land routine.
5. **Wall-clock/action budget:** end mission and recover locally.
6. **Target absent or not confirmed:** report incomplete; land safely.

## Memory boundaries

- **Run state (ephemeral):** mission, active names, observations, action history, remaining budgets. Destroy after final result except for the run log.
- **Scenario registry (persistent configuration):** fixed map and landmark identifiers used by experiments.
- **Semantic memory (optional future work):** validated user aliases or approved reusable facts. Never auto-save unverified LLM planner guesses or raw private images.

## Data flow and trust boundaries

The LLM planner output is untrusted input. Parse it as data, validate against the action schema, and pass only approved values to the simulator adapter. The simulator and flight controller remain the authority for physical state and low-level stabilization. The local safety gate must remain operational if the cloud endpoint is unavailable.

