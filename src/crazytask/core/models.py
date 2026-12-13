"""Shared data contracts for one CrazyTask run."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


# The action names define the shared vocabulary for planner responses and simulator dispatch.
class ActionName(StrEnum):
    TAKEOFF = "takeoff"
    MOVE_TO_WAYPOINT = "move_to_waypoint"
    INSPECT_LOCATION = "inspect_location"
    RETURN_HOME = "return_home"
    LAND = "land"
    COMPLETE = "complete"


@dataclass(frozen=True)
class Mission:
    text: str
    target_name: str = "MedKit"
    home_name: str = "Home"
    max_steps: int = 20
    timeout_seconds: float = 120.0


@dataclass(frozen=True)
class ProposedAction:
    name: ActionName
    arguments: dict[str, Any] = field(default_factory=dict)
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name.value, "arguments": self.arguments, "note": self.note}


@dataclass(frozen=True)
class Observation:
    position: tuple[float, float, float]
    home_position: tuple[float, float, float]
    airborne: bool
    target_name: str
    target_position: tuple[float, float, float] | None
    target_confirmed: bool
    last_action_ok: bool | None
    last_action_message: str
    image_data_uri: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PerceptionSnapshot:
    """Reasoned scene report produced by the perception agent."""

    observation: Observation
    scene_summary: str
    visible_landmarks: tuple[str, ...] = ()
    target_visible: bool = False
    target_confirmed: bool = False
    estimated_target_position: tuple[float, float, float] | None = None
    confidence: float = 0.0
    target_bearing_rad: float | None = None
    front_range_m: float | None = None
    heading_rad: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "telemetry": {
                "position": self.observation.position,
                "home_position": self.observation.home_position,
                "airborne": self.observation.airborne,
                "last_action_ok": self.observation.last_action_ok,
                "last_action_message": self.observation.last_action_message,
            },
            "scene_summary": self.scene_summary,
            "visible_landmarks": list(self.visible_landmarks),
            "target_visible": self.target_visible,
            "target_confirmed": self.target_confirmed,
            "estimated_target_position": self.estimated_target_position,
            "confidence": self.confidence,
            "target_bearing_rad": self.target_bearing_rad,
            "front_range_m": self.front_range_m,
            "heading_rad": self.heading_rad,
        }


@dataclass
class RunEvent:
    step: int
    kind: str
    detail: str
    data: dict[str, Any] | None = None


@dataclass
class RunResult:
    run_id: str
    mission: str
    status: str
    steps: int
    summary: str
    events: list[RunEvent]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "mission": self.mission,
            "status": self.status,
            "steps": self.steps,
            "summary": self.summary,
            "events": [asdict(event) for event in self.events],
        }
