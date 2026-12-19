"""Interpret one operator utterance as a reply and, optionally, one flight action."""

from __future__ import annotations

from dataclasses import dataclass
import os

from crazytask.core.models import ActionName, Observation, ProposedAction
from crazytask.providers.transport import request_json


@dataclass(frozen=True)
class OperatorDecision:
    reply: str
    action: ProposedAction | None
    circle_radius: float | None = None


class SmolCommandProvider:
    """Translate one utterance into an intent; geometry stays in Python."""

    def __init__(self, model):
        self.model = model

    def interpret(self, utterance, observation, history):
        import math

        moves = {"right": (1, 0), "left": (-1, 0), "forward": (0, 1), "back": (0, -1)}
        intents = ["circle", "takeoff", "land", "return_home", *moves, "clarify"]
        schema = {"type": "object", "properties": {
            "intent": {"type": "string", "enum": intents},
            "meters": {"type": "number"}}, "required": ["intent", "meters"],
            "additionalProperties": False}
        prompt = ('Translate one simulated flight command into JSON. meters is the requested radius, '
                  'height or displacement in metres. Use clarify for missing measurements, multiple '
                  'commands or unsupported requests. Examples: "fly a circle of radius 0.7 m" -> '
                  '{"intent":"circle","meters":0.7}; "move left 20 cm" -> {"intent":"left","meters":0.2}; '
                  '"land" -> {"intent":"land","meters":0}; "go home" -> {"intent":"return_home","meters":0}. '
                  f'Operator command: {utterance}')
        result = self.model.ask("operator", prompt, schema=schema)
        intent, meters = result.get("intent"), result.get("meters")
        if intent == "clarify" or intent not in intents:
            return OperatorDecision("Please give one flight command and a distance when needed.", None)
        if intent in ("land", "return_home"):
            return OperatorDecision(intent, ProposedAction(ActionName(intent)))
        if type(meters) not in (int, float) or not math.isfinite(meters) or meters <= 0:
            raise ValueError("A positive distance in metres is required.")
        if intent == "circle":
            return OperatorDecision(f"One horizontal circle, radius {meters:g} m.", None, meters)
        if intent == "takeoff":
            return OperatorDecision(f"Take off to {meters:g} m.", ProposedAction(ActionName.TAKEOFF, {"height": meters}))
        x, y, z = observation.position
        dx, dy = moves[intent]
        return OperatorDecision(f"Move {intent} {meters:g} m.", ProposedAction(ActionName.MOVE_TO_WAYPOINT,
                                {"x": x + meters * dx, "y": y + meters * dy, "z": z}))


class HTTPCommandProvider:
    """Use a text LLM for supervised, one-command-at-a-time drone control."""

    def __init__(self, endpoint: str, model: str, api_key: str = "", timeout: float = 120.0,
                 api_format: str = "chat") -> None:
        if not endpoint or not model:
            raise ValueError("Planner URL and model are required for command mode")
        self.endpoint, self.model, self.api_key = endpoint, model, api_key
        self.timeout, self.api_format = timeout, api_format

    @classmethod
    def from_environment(cls) -> "HTTPCommandProvider":
        return cls(
            os.getenv("CRAZYTASK_PLANNER_URL", "http://127.0.0.1:11434/v1/chat/completions"),
            os.getenv("CRAZYTASK_PLANNER_MODEL", "llama3:latest"),
            os.getenv("CRAZYTASK_PLANNER_API_KEY", ""),
            float(os.getenv("CRAZYTASK_COMMAND_TIMEOUT", "120")),
            os.getenv("CRAZYTASK_PLANNER_API_FORMAT", "chat"),
        )

    def interpret(self, utterance: str, observation: Observation, history: list[dict]) -> OperatorDecision:
        """The fixed world frame is explicit: right=+x and forward=+y."""
        body = {
            "model": self.model,
            "instructions": (
                "You interpret an operator's message to a simulated drone. Return exactly one JSON object "
                "with reply (short string) and action (object or null). Never claim movement occurred; the "
                "local controller will execute or reject the proposal. For nonflight questions, set action=null. "
                "For flight commands, choose exactly one of takeoff, move_to_waypoint, return_home, land. "
                "Use absolute world coordinates in meters: right is +x, left is -x, forward is +y, "
                "backward is -y. This is not a body-relative heading. For a directional move, add the "
                "requested displacement to the current x/y position and keep current z unless specified. "
                "Never invent a distance: ask the operator when missing. Takeoff uses height; "
                "move_to_waypoint uses x, y, z; return_home and land use empty arguments. "
                "If the request contains multiple flight steps, propose only the first and explain that "
                "the operator must request the next step separately."
            ),
            "operator_message": utterance,
            "telemetry": {"position": observation.position, "home_position": observation.home_position,
                          "airborne": observation.airborne, "last_action_message": observation.last_action_message},
            "recent_turns": history[-6:],
            "response_format": {"reply": "short string", "action": {
                "name": "takeoff | move_to_waypoint | return_home | land", "arguments": "object"} },
        }
        result = request_json(self.endpoint, self.api_key, body, self.timeout, self.api_format)
        reply = result.get("reply")
        raw = result.get("action")
        if not isinstance(reply, str):
            raise RuntimeError("Command model must return a text reply")
        if raw is None:
            return OperatorDecision(reply, None)
        if not isinstance(raw, dict) or not isinstance(raw.get("arguments"), dict):
            raise RuntimeError("Command model action must contain an arguments object")
        try:
            name = ActionName(raw["name"])
        except (KeyError, ValueError, TypeError) as exc:
            raise RuntimeError("Command model proposed an unknown action") from exc
        if name not in {ActionName.TAKEOFF, ActionName.MOVE_TO_WAYPOINT,
                        ActionName.RETURN_HOME, ActionName.LAND}:
            raise RuntimeError("Command mode permits only supervised flight actions")
        return OperatorDecision(reply, ProposedAction(name, raw["arguments"]))
