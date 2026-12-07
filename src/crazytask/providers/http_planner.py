"""Generic JSON-over-HTTP adapter for a local or cloud LLM mission planner."""

from __future__ import annotations

import json
import os
from crazytask.providers.transport import request_json

from crazytask.core.models import ActionName, Mission, PerceptionSnapshot, ProposedAction


class GenericHTTPPlannerProvider:
    """Vendor-neutral contract adapter; vendor APIs may need their own translation layer."""

    def __init__(self, endpoint: str, api_key: str, model: str, request_timeout: float = 45.0, api_format: str = "generic") -> None:
        if not endpoint:
            raise ValueError("CRAZYTASK_PLANNER_URL is required for the HTTP planner provider")
        if not model:
            raise ValueError("CRAZYTASK_PLANNER_MODEL is required for the HTTP planner provider")
        self.endpoint = endpoint
        self.api_key = api_key
        self.model = model
        self.request_timeout = request_timeout
        self.api_format = api_format

    @classmethod
    def from_environment(cls) -> "GenericHTTPPlannerProvider":
        return cls(
            endpoint=os.environ.get("CRAZYTASK_PLANNER_URL", ""),
            api_key=os.environ.get("CRAZYTASK_PLANNER_API_KEY", ""),
            model=os.environ.get("CRAZYTASK_PLANNER_MODEL", ""),
            api_format=os.getenv("CRAZYTASK_PLANNER_API_FORMAT", "generic"),
        )

    def propose_action(self, mission: Mission, perception: PerceptionSnapshot, history: list[dict]) -> ProposedAction:
        body = {
            "model": self.model,
            "instructions": (
                "You are CrazyTask's Mission Planner Agent. Reason over the operator's mission, the Perception "
                "Agent's latest scene report, drone telemetry, and action history. Select exactly one next action "
                "from allowed_actions. Use only the supplied action schema; never issue motor-level commands. "
                "When the target is confirmed, return to Home and land. If evidence is uncertain, inspect or search "
                "within the configured bounds. Give a brief action note, not a hidden chain-of-thought transcript."
            ),
            "mission": mission.text,
            "observation": perception.to_dict(),
            "history": history[-8:],
            "allowed_actions": {
                "takeoff": {"height": "meters, 0.2 to 1.5"},
                "move_to_waypoint": {"x": "meters, -3 to 3", "y": "meters, -3 to 3", "z": "meters, 0.2 to 1.5"},
                "inspect_location": {"target": mission.target_name},
                "return_home": {}, "land": {}, "complete": {},
            },
            "maximum_move_m": 2.0,
            "response_format": {"name": "action", "arguments": "object", "note": "short string"},
        }
        payload = request_json(self.endpoint, self.api_key, body, self.request_timeout, self.api_format)

        # Normalize the endpoint response into one known action. The local gate checks its flight conditions.
        action_data = payload.get("action", payload)
        try:
            name = ActionName(action_data["name"])
            arguments = action_data.get("arguments", {})
            note = action_data.get("note", "")
        except (KeyError, ValueError, TypeError) as exc:
            raise RuntimeError("Planner response must contain an allowed action name and arguments object") from exc
        if not isinstance(arguments, dict) or not isinstance(note, str):
            raise RuntimeError("Planner action arguments must be an object and note must be a string")
        return ProposedAction(name, arguments, note)


