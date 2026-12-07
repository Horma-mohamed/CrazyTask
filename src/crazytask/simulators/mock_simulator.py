"""Deterministic mock Crazyflie backend for early harness development."""

from __future__ import annotations

from dataclasses import dataclass
from crazytask.core.models import ActionName, Observation, ProposedAction


@dataclass
class MockCrazyflieSimulator:
    """Small deterministic world; replace with CrazySim adapter in a later milestone."""

    home_position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    target_position: tuple[float, float, float] | None = (1.0, 1.0, 0.5)
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    airborne: bool = False
    target_confirmed: bool = False
    last_action_ok: bool | None = None
    last_action_message: str = "Run initialized."

    def observe(self, target_name: str, *, include_image: bool = True) -> Observation:
        del include_image
        return Observation(
            position=self.position,
            home_position=self.home_position,
            airborne=self.airborne,
            target_name=target_name,
            target_position=self.target_position,
            target_confirmed=self.target_confirmed,
            last_action_ok=self.last_action_ok,
            last_action_message=self.last_action_message,
        )

    def execute(self, action: ProposedAction, target_name: str) -> tuple[bool, str]:
        args = action.arguments
        # Apply each action as an immediate state change for deterministic harness runs.
        if action.name == ActionName.TAKEOFF:
            height = float(args["height"])
            self.airborne = True
            self.position = (self.position[0], self.position[1], height)
            message = f"Takeoff complete at {height:.1f} m."
        elif action.name == ActionName.MOVE_TO_WAYPOINT:
            self.position = (float(args["x"]), float(args["y"]), float(args["z"]))
            message = "Waypoint reached in mock simulation."
        elif action.name == ActionName.INSPECT_LOCATION:
            self.target_confirmed = self.target_position is not None and self.position[:2] == self.target_position[:2]
            message = f"{target_name} {'confirmed' if self.target_confirmed else 'not visible'} at this location."
        elif action.name == ActionName.RETURN_HOME:
            self.position = (self.home_position[0], self.home_position[1], self.position[2])
            message = "Returned to home coordinates."
        elif action.name == ActionName.LAND:
            self.position = (self.position[0], self.position[1], 0.0)
            self.airborne = False
            message = "Landed at the current position."
        elif action.name == ActionName.COMPLETE:
            message = "Planner ended the mission without completing the target search."
        else:  # pragma: no cover - ActionName parsing prevents this branch.
            message = "Unsupported action."
            self.last_action_ok = False
            self.last_action_message = message
            return False, message
        self.last_action_ok = True
        self.last_action_message = message
        return True, message
