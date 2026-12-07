# Mission Planner cloud adapter contract

## Why this boundary exists

Cloud LLM APIs do not all share one request format or structured-output feature. CrazyTask defines an internal contract and expects a thin provider-specific adapter to translate it to the chosen service. The generic HTTP adapter accepts this contract directly; it does not itself implement a vendor's native function-calling API. A provider adapter can expose CrazyTask actions as native tools, then translate the selected tool call into the response below. The Perception Agent has its own contract in [PERCEPTION_ADAPTER_CONTRACT.md](PERCEPTION_ADAPTER_CONTRACT.md).

## Internal request

```json
{
  "model": "provider-model-name",
  "mission": "Find MedKit, inspect it, and return Home.",
  "observation": {
    "telemetry": {
      "position": [0.0, 0.0, 0.5],
      "home_position": [0.0, 0.0, 0.0],
      "airborne": true,
      "last_action_ok": true,
      "last_action_message": "Waypoint reached"
    },
    "scene_summary": "Red box visible near the right side of the view.",
    "visible_landmarks": ["MedKit"],
    "target_visible": true,
    "target_confirmed": false,
    "estimated_target_position": [1.0, 1.0, 0.5],
    "confidence": 0.88
  },
  "history": [],
  "allowed_actions": ["takeoff", "move_to_waypoint", "inspect_location", "return_home", "land", "complete"],
  "response_format": {
    "name": "action",
    "arguments": "object",
    "note": "short string"
  }
}
```

## Expected response

```json
{
  "action": {
    "name": "move_to_waypoint",
    "arguments": {"x": 1.0, "y": 1.0, "z": 0.5},
    "note": "Move toward the visible target area."
  }
}
```

The adapter must reject unknown action names, non-object arguments, and malformed JSON. The harness performs a second validation and safety check regardless of provider-side constraints. The LLM is asked for one high-level action each loop; it never sends motor-level controls.

This request contains the Perception Agent's report. The planner adapter does not receive the raw image or configured target coordinates; estimates come through the perception report. This keeps the two-agent handoff explicit and avoids sending the same image to both cloud calls. The configured landmark map is used for navigation context, while visual confirmation must still come from the Perception Agent.

## Provider-specific implementation checklist

1. Confirm the selected API accepts text plus image input.
2. Confirm the API can return constrained JSON or a tool/action call.
3. Confirm the planner accepts the perception report as structured input.
4. Add authentication from environment variables; never hardcode or log secrets.
5. Configure network timeout and bounded retry policy.
6. Preserve request ID, model/version, latency, and sanitized error details in logs.
7. Test malformed, incomplete, unsafe, and delayed responses against the local harness.

Do not send private user data or unrelated run history. Send only the active mission context needed for the current action.
