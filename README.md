# CrazyTask



Natural-language missions for a Crazyflie in the CrazySim 3D Software-in-the-Loop simulator.



CrazyTask runs a local harness around two reasoning roles: a Perception Agent turns a live camera frame and telemetry into scene facts, and a Mission Planner chooses one allowed high-level action. CrazyTask checks each action locally and sends flight commands to CrazySim through Bitcraze cflib. The models do not issue motor commands.



## Runtime status



- Default runtime: CrazySim SITL, using real cflib connection, Crazyflie estimator telemetry, and high-level commander actions.

- Default providers: HTTP planner and HTTP visual perception. They may use local or cloud models and must be configured.

- Camera input: requires a local HTTP relay that serves the latest CrazySim camera frame as an image. See [CrazySim setup](docs/CRAZYSIM_SETUP.md).

- Mock simulator and mock agents: retained only for explicitly selected harness development, not for evaluation or demo results.

- Live CrazySim telemetry and camera retrieval have been verified. Stable route completion and a full visual-agent mission remain unverified.



## Start a live run



For the verified installation path, connection checks, measured flight experiment,

local/cloud model options, and a code reading guide, see [Testing CrazyTask](docs/TESTING.md). For a full walkthrough of the Python code, see the [codebase guide](docs/CODEBASE_GUIDE.md).



Install CrazySim and the optional cflib dependency, copy `.env.example` to `.env`, configure the simulation and cloud providers, then run:



```powershell

crazytask --simulator crazysim --planner-provider http --perception-provider http --mission "Find the MedKit, inspect it, and return Home."

```



See [docs/CRAZYSIM_SETUP.md](docs/CRAZYSIM_SETUP.md) for install prerequisites, environment variables, camera relay requirements, and startup order.



For harness-only development, select mocks explicitly:



```powershell

crazytask --simulator mock --planner-provider mock --perception-provider mock

```



## Architecture



```mermaid

flowchart LR

    U[Operator mission] --> H[Run harness]

    H --> T[Crazyflie tools]

    T --> S[CrazySim SITL]

    S --> O[Camera frame and state estimate]

    O --> P[Cloud Perception Agent]

    P --> R[Structured scene report]

    R --> D[Cloud Mission Planner]

    D --> G[Local safety gate]

    G -->|approved action| T

    G -->|rejected action| D

    H --> L[Run event log]

```



Cloud calls happen between discrete high-level flight actions. The Crazyflie firmware and its flight controller handle low-level stabilization. CrazyTask enforces the action allowlist, flight envelope, per-run limits, and return-home recovery.



## Main project folders



```text

config/                 Safety and run configuration

missions/               Example missions and scenarios

src/crazytask/agents/   Perception and planner reasoning roles

src/crazytask/harness/  Run loop and event handling

src/crazytask/safety/   Local action validation

src/crazytask/tools/    Allowlisted Crazyflie commands

src/crazytask/simulators/ CrazySim adapter and explicit mock backend

src/crazytask/providers/ Cloud and explicit mock providers

evaluation/             Evaluation scripts and metric definitions

media/                  Demo assets and links


docs/                   Architecture, setup, and provider contracts

```



The cloud endpoints currently implement CrazyTask's generic JSON contracts. A provider-specific translation layer may be needed for your chosen model platform. See [the detailed plan](docs/PROJECT_PLAN.md), [system design](docs/SYSTEM_DESIGN.md), and [provider contracts](docs/).



## Assignment milestones



1. Launch CrazySim, verify telemetry and camera frames, and run a scripted simulator mission.

2. Connect the cloud vision model and tool-calling LLM. Demonstrate a complete mission and an error-recovery case.

3. Generate and save synthetic CrazySim trajectories for development and held-out scenarios. Score success from simulator evidence and report actual tool executions and held-out results.

4. Record the simulator demo, publish the standalone code repository, and submit the report to `03-Agent-Embodied/submissions/`. The [project plan](docs/PROJECT_PLAN.md#10-submission-checklist) lists the required filename, PR title, and links.

## Latest verification - December 7, 2026

The 18 Python unit tests pass, but they use mocks and do not start CrazySim.
Live CrazySim telemetry and camera retrieval have been verified. Some fresh
runs have taken off, including a December 7 run that reached 0.52 m, but its
horizontal waypoint ended in a crash/lock. A gentler trial reached 0.57 m,
then the safety gate rejected the next waypoint after the hover pause because
the measured position was too far away. Other runs failed at takeoff.
No scripted run has completed a stable takeoff, waypoint, return, and landing route. See the
[live flight record](evaluation/evidence/2026-12-07/live-takeoff-failure.json) and
[testing guide](docs/TESTING.md) for the separate checks.
