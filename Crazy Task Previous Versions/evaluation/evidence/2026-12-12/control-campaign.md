# CrazyTask flight-control campaign — 2026-12-12

## Conditions

- WSL Ubuntu, CrazySim `cf2x_T350`, single simulated drone, empty default scene
  for scripted trials.
- Physics step `0.002 s`; firmware, physics, and camera relay pinned to separate
  WSL CPU cores. One fresh simulator instance per scripted trial.
- High-level Crazyflie commander, requested waypoint speed `0.10 m/s`, 5 s
  hover after takeoff (8 s in the dedicated hover trial).
- Experimental `--t350-stable` profile: T350 hover calibration, softened
  horizontal and vertical gains, and reduced yaw gains. The controller profile
  is set by the adapter; no language model supplies motor commands.
- Pass requires all waypoints and landing to complete, no tumble/lock, and
  altitude to remain above `0.18 m` after takeoff and before landing.

## Scripted results without SmolVLM

| Maneuver | Result | Lowest prelanding altitude |
| --- | --- | ---: |
| 8 s hover | Pass | 0.498 m |
| Straight out and back | Pass | 0.496 m |
| Sideways out and back | Pass | 0.500 m |
| Two forward/reverse cycles | Pass | 0.498 m |
| Four-corner square | Pass | 0.497 m |
| 16-segment circle | Pass | 0.499 m |

Each result is one run, so this table describes demonstrated maneuvers rather
than an estimated mission success probability. All six trials landed without
recorded tumble/lock samples. Full local traces are in
`results/control-*-yaw-tuned.json` and are ignored by Git because they are
large and specific to this machine.

## Diagnosis and comparison

The initial `0.001 s` simulator setting repeatedly failed during firmware
setup. Firmware output included a receive-queue assertion at `socketlink.c:96`.
At `0.002 s`, an untuned hover and straight route passed, but a reversal run
fell during its first horizontal leg after a long telemetry gap. Pinning
firmware and physics to separate cores removed such gaps in the next reversal
run, which passed.

The square and circle still fell on their third move with separate-core
scheduling. During the failing square run, controller thrust initially stayed
near hover while opposite motor pairs alternated near minimum and maximum PWM.
Roll and pitch readings remained comparatively small. Reducing the T350 yaw
gains removed that motor-pair saturation in the next square trial, which passed.
The subsequent circle and other scripted maneuvers passed with the same
profile. This is evidence for a yaw/motor-mixing control problem; more repeated
trials would be needed to quantify reliability.

## SmolVLM comparison

One camera-enabled MedKit run used the same tuned controller, `0.002 s`
physics step, and separate CPU cores. The bounded SmolVLM trial completed
takeoff, its fixed `(0.35, 0, 0.5)` waypoint, visual inspection, return home,
and landing with guardrails enabled. During approach through the prelanding
hover, logged altitude stayed from `0.4996` to `0.5022 m`, including two image
inference calls of approximately 10.4 and 10.6 seconds. No telemetry interval
above 300 ms or tumble/lock was recorded. The local full trace is
`results/control-smolvlm-tuned.json`.

The SmolVLM trial's waypoint distance is currently chosen in Python. The model
classifies target visibility and approves a constrained action stage. This run
does not test model-generated distances, obstacle avoidance, or search across
different target locations.

## Visible viewer checks

The WSL viewer now draws drone pose on a separate CPU core at 5 frames/s.
The flight client was also pinned to a fifth core. A visible, 16-segment circle
passed and landed (`results/control-circle-visible-3.json`). A separate visible
camera-enabled MedKit mission passed and landed
(`results/control-smolvlm-visible.json`). The visible operator-console test
also completed a model-interpreted 0.35 m radius circle and landing.

Two earlier viewer-enabled circle attempts did not complete: one held altitude
but timed out at waypoint 14; another encountered stale telemetry during
takeoff. The viewer is functional, but these observations do not establish
viewer-enabled flight reliability. The six-row table above records the initial
headless tests; it should not be read as six passing visible tests.

A separate live operator-console run did test a **user-specified** metric
command. SmolVLM interpreted `fly a circle of radius 0.35 m` as radius `0.35 m`.
The console generated and checked the 16 waypoints, reported their completion,
and then executed a user-requested landing. That demonstrates instruction
parsing and execution of a requested radius; it does not demonstrate that
SmolVLM estimated metric distance from the camera.
