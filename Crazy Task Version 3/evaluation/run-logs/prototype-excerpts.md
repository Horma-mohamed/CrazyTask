# Earlier prototype log excerpts

These are representative runs from the earlier project versions. They are outside the V3 evaluation batch. The excerpts retain the logged outcomes and selected evidence.

## SmolVLM

### medkit-live-2026-12-12.json

Fixed-scene medkit success using a predefined route and two visual checks.

```text
Status: success
Mission completed and landed at home.
Steps: 5; elapsed: 50.3 s
CrazySim takeoff reached 0.50 m.
CrazySim reached waypoint (0.35, 0.00, 0.50).
First-aid marker visible.
Inspection is visual: a fresh camera frame will be sent to the Perception Agent.
First-aid marker visible.
CrazySim returned to the configured home coordinates.
CrazySim landing completed.
```

### smolvlm-mission.json

An early action-selection trial was rejected because the planner proposed inspection before takeoff.

```text
Status: provider_error
Planner agent failed: Invalid model action 'inspect' for options takeoff, wait
```

### medkit-search-left-image-skip.json

Orbit completed, but inspection could not be confirmed.

```text
Status: provider_error
Planner agent failed: MedKit not visible after the orbit; inspection is unconfirmed
CrazySim returned to the configured home coordinates.
CrazySim landing completed.
```

### medkit-search-left-validated.json

A fresh camera frame was unavailable during a side-position trial.

```text
Status: perception_error
HTTP 503: Waiting for a fresh simulator camera frame
```

## Jevol and Qwen

### live-text-review.json

Return and landing were recorded. The text-only review supplied the completion judgment, so the box inspection remains unverified.

```text
Find the orange box, approach it for a visual inspection, then return home.
Status: complete
Task goal reported complete; returned home.
{'kind': 'movement', 'message': 'CrazySim reached waypoint (-0.00, 0.00, 0.48).'}
{'kind': 'movement', 'message': 'CrazySim reached waypoint (0.20, 0.13, 0.48).'}
{'kind': 'movement', 'message': 'CrazySim reached waypoint (0.30, 0.34, 0.48).'}
{'kind': 'progress_review', 'state': 'complete', 'image_supplied': False}
{'kind': 'return_home', 'message': 'CrazySim returned to the configured home coordinates.'}
{'kind': 'land', 'message': 'CrazySim landing completed.'}
```

### latest-altitude-debug.json

Altitude-envelope and airborne checks rejected movements before the operator interrupted.

```text
fly toward the orange box
Status: interrupted
Operator interrupted the mission; recovery attempted.
waypoint altitude is outside the configured flight envelope
movement rejected while the drone is not airborne
```

### general-missions.jsonl

Two separate CLI attempts illustrate a Qwen timeout and an altitude loss.

```text
Record 6: take off go left closer to the wall and then return  and land.
Mission ended: error; recovery attempted. Returned home and landed. Reason: Ollama request failed after 120.5s (limit 120s): {"type": "TimeoutError", "message": "timed out"} Executed 3 navigation movements.
Record 7: take off go left closer to the wall and then return and land.
Mission ended: flight_error; recovery attempted. No airborne recovery was needed. Executed 3 navigation movements.
CrazySim action failed: Altitude dropped below 0.18 m during flight: (0.20094791054725647, 0.6010289192199707, 0.07276613265275955)
```

## Scripted control without a model

### control-square-pinned.json

A scripted square reproduced altitude loss independently of the planner.

```text
passed=False
CrazySim action failed: Altitude dropped below 0.18 m during flight: (0.02293902263045311, 0.5033604502677917, 0.12678425014019012)
```

### control-square-yaw-tuned.json

A later tuned square trial passed.

```text
passed=True
```
