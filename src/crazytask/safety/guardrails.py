"""Local allowlist, argument, and flight-envelope checks."""

from __future__ import annotations

from dataclasses import dataclass
import math

from crazytask.core.models import ActionName, Observation, ProposedAction


@dataclass(frozen=True)
class SafetyLimits:
    min_x: float = -3.0
    max_x: float = 3.0
    min_y: float = -3.0
    max_y: float = 3.0
    min_altitude: float = 0.2
    max_altitude: float = 1.5
    max_move_per_action: float = 2.0
    home_tolerance: float = 0.25


class SafetyGate:
    def __init__(self, limits: SafetyLimits | None = None) -> None:
        self.limits = limits or SafetyLimits()

    def validate(self, action: ProposedAction, observation: Observation) -> tuple[bool, str]:
        # Check the proposed tool arguments against the latest simulator state before execution.
        if not isinstance(action.name, ActionName) or not isinstance(action.arguments, dict):
            return False, "unknown tool or malformed arguments"
        if not all(math.isfinite(v) for v in observation.position + observation.home_position):
            return False, "position telemetry must be finite"
        args = action.arguments
        if action.name == ActionName.TAKEOFF:
            height = args.get("height")
            if not isinstance(height, (int, float)) or isinstance(height, bool):
                return False, "takeoff requires numeric height"
            if not self.limits.min_altitude <= height <= self.limits.max_altitude:
                return False, "takeoff height is outside the configured flight envelope"
            if observation.airborne:
                return False, "takeoff rejected because the drone is already airborne"
        elif action.name == ActionName.MOVE_TO_WAYPOINT:
            if not observation.airborne:
                return False, "movement rejected while the drone is not airborne"
            values = [args.get(key) for key in ("x", "y", "z")]
            if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in values):
                return False, "move_to_waypoint requires numeric x, y, and z"
            x, y, z = values
            if "yaw_rad" in args:
                yaw = args["yaw_rad"]
                if (not isinstance(yaw, (int, float)) or isinstance(yaw, bool)
                        or not math.isfinite(yaw) or not -math.pi <= yaw <= math.pi):
                    return False, "waypoint yaw_rad must be within -pi to pi radians"
            if not self.limits.min_x <= x <= self.limits.max_x or not self.limits.min_y <= y <= self.limits.max_y:
                return False, "waypoint is outside the configured map bounds"
            if not self.limits.min_altitude <= z <= self.limits.max_altitude:
                return False, "waypoint altitude is outside the configured flight envelope"
            # Limit the full three-dimensional displacement of a single waypoint command.
            distance = sum((a - b) ** 2 for a, b in zip(observation.position, (x, y, z))) ** 0.5
            if distance > self.limits.max_move_per_action:
                return False, "waypoint exceeds the configured maximum movement per action"
        elif action.name == ActionName.INSPECT_LOCATION:
            if not observation.airborne:
                return False, "inspection rejected while the drone is not airborne"
            if args.get("target") != observation.target_name:
                return False, "inspection target does not match the active mission target"
        elif action.name == ActionName.RETURN_HOME:
            if not observation.airborne:
                return False, "return_home rejected while the drone is not airborne"
        elif action.name == ActionName.LAND:
            if not observation.airborne:
                return False, "land rejected because the drone is already landed"
            # Check the landing footprint in the horizontal plane. The landing command handles descent.
            horizontal_distance = sum(
                (a - b) ** 2 for a, b in zip(observation.position[:2], observation.home_position[:2])
            ) ** 0.5
            if horizontal_distance > self.limits.home_tolerance:
                return False, "landing rejected away from the home landing area; return_home first"
        elif action.name == ActionName.COMPLETE:
            if not observation.target_confirmed:
                return False, "mission cannot be marked complete before target confirmation"
            if observation.airborne:
                return False, "mission cannot be marked complete before landing"
            if math.dist(observation.position[:2], observation.home_position[:2]) > self.limits.home_tolerance:
                return False, "completion requires landing at home"
        return True, "approved"
