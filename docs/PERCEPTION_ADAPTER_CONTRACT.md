# Perception Agent cloud adapter contract

The Perception Agent is a reasoning component in its own right. It receives the current image and permitted telemetry, then returns a structured interpretation to the Mission Planner Agent. It does not issue flight commands.

## Request

```json
{
  "model": "provider-vision-model",
  "target_name": "MedKit",
  "image_data_uri": "data:image/jpeg;base64,...",
  "telemetry": {
    "position": [0.0, 0.0, 0.5],
    "home_position": [0.0, 0.0, 0.0],
    "airborne": true,
    "last_action_ok": true,
    "last_action_message": "Waypoint reached"
  },
  "response_format": {
    "scene_summary": "string",
    "visible_landmarks": "array of strings",
    "target_visible": "boolean",
    "target_confirmed": "boolean",
    "estimated_target_position": "three-number array or null",
    "confidence": "number from 0 to 1"
  }
}
```

The request deliberately excludes hidden simulator target coordinates and simulator-only target labels. The model must ground its report in the camera image and permitted state. If it cannot estimate a target coordinate, return `null`; the planner can continue a bounded search.

## Response

```json
{
  "scene_summary": "Red box visible near the right side of the view.",
  "visible_landmarks": ["MedKit"],
  "target_visible": true,
  "target_confirmed": false,
  "estimated_target_position": [1.0, 1.0, 0.5],
  "confidence": 0.88
}
```

The Perception Agent should report observations and uncertainty, not decide the mission's next action. The Mission Planner Agent consumes this report together with the mission and run history.

## Current status

The generic HTTP adapter implements this contract shape. Actual providers may use different image and structured-output formats; the adapter will need vendor-specific translation. The mock perception provider uses simulator scenario metadata strictly for development and is not evidence of visual-recognition performance.
