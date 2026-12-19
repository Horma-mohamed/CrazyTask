"""Search a bounded scene, approach a measured MedKit, orbit, and return.

SmolVLM decides whether the marker is visible. Image geometry and the simulated
front range sensor estimate its location; the local planner chooses short,
guarded waypoints. The scene's ground-truth MedKit coordinates are never read.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass, field
from io import BytesIO
import json
import math
from pathlib import Path

from PIL import Image

from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import ActionName, Mission, PerceptionSnapshot, ProposedAction
from crazytask.harness.agent_run import AgentRun
from crazytask.safety.guardrails import SafetyGate, SafetyLimits
from crazytask.simulators.crazysim_adapter import CrazySimAdapter
from crazytask.smolvlm_trial import SmolVLMTrial
from crazytask.tools.crazyflie_tools import CrazyflieTools


ORBIT_RADIUS_M = 0.70
SCAN_HEADINGS = (0.8, -0.8, 1.4, -1.4, math.pi)


def wrap_angle(angle: float) -> float:
    return (angle + math.pi) % (2 * math.pi) - math.pi


def marker_bearing(image_data_uri: str) -> float | None:
    """Locate the bright cross after VLM confirmation; return camera bearing."""
    image = Image.open(BytesIO(base64.b64decode(image_data_uri.split(",", 1)[1]))).convert("L")
    width, height = image.size
    white_x = [index % width for index, value in enumerate(image.tobytes()) if value >= 170]
    if len(white_x) < 8:
        return None
    center_x = (min(white_x) + max(white_x)) / 2
    focal_x = (height / 2) / math.tan(math.radians(70) / 2)
    # In CrazySim's FPV camera, +world-y appears on the left of the image.
    return math.atan((width / 2 - center_x) / focal_x)


@dataclass
class SearchState:
    phase: str = "scan"
    scan_index: int = 0
    align_attempts: int = 0
    target_xy: tuple[float, float] | None = None
    route: list[ProposedAction] = field(default_factory=list)
    orbit_start: tuple[float, float] | None = None


class SearchPerceptionProvider:
    def __init__(self, model: SmolVLMTrial, backend: CrazySimAdapter, state: SearchState):
        self.model, self.backend, self.state = model, backend, state
        self.inspect_image = None

    def needs_image(self):
        return self.state.phase in {"scan", "aligned", "inspect", "confirm"}

    def analyze(self, observation):
        if self.state.phase == "inspect" and observation.image_data_uri:
            self.inspect_image = base64.b64decode(observation.image_data_uri.split(",", 1)[1])
        heading, front_range = self.backend.heading_and_range() if observation.airborne else (0.0, None)
        visible = False
        bearing = None
        if observation.airborne and self.state.phase in {"scan", "aligned", "inspect", "confirm"}:
            result = self.model.ask(
                "perception",
                'Find a bright white plus on a dark rectangular first-aid panel. '
                'Examples: plain wall -> {"visible":false}; dark panel with white '
                'plus -> {"visible":true}; unclear bright blob -> {"visible":false}. '
                'Inspect this image. Return only JSON with boolean key "visible".',
                observation.image_data_uri,
                schema={"type": "object", "properties": {"visible": {"type": "boolean"}},
                        "required": ["visible"], "additionalProperties": False})
            if not isinstance(result.get("visible"), bool):
                raise ValueError("SmolVLM perception must return a boolean visible")
            visible = result["visible"]
            if visible:
                bearing = marker_bearing(observation.image_data_uri)
                visible = bearing is not None
        confirmed = (self.state.phase == "confirm" and visible
                     and observation.last_action_ok is True
                     and "Inspection is visual" in observation.last_action_message)
        summary = ("MedKit marker visible" if visible else "MedKit marker not confirmed")
        return PerceptionSnapshot(observation, summary, target_visible=visible,
                                  target_confirmed=confirmed,
                                  estimated_target_position=(self.state.target_xy[0], self.state.target_xy[1], 0.55)
                                  if self.state.target_xy else None,
                                  confidence=1.0 if visible else 0.0,
                                  target_bearing_rad=bearing, front_range_m=front_range,
                                  heading_rad=heading)


class SearchPlannerProvider:
    def __init__(self, state: SearchState):
        self.state = state

    @staticmethod
    def _move(x: float, y: float, yaw: float) -> ProposedAction:
        return ProposedAction(ActionName.MOVE_TO_WAYPOINT,
                              {"x": x, "y": y, "z": 0.5, "yaw_rad": wrap_angle(yaw)})

    def _approach_route(self, position, target, heading):
        goal = (target[0] - ORBIT_RADIUS_M * math.cos(heading),
                target[1] - ORBIT_RADIUS_M * math.sin(heading))
        distance = math.dist(position[:2], goal)
        count = max(1, math.ceil(distance / 0.18))
        return [self._move(position[0] + (goal[0] - position[0]) * i / count,
                           position[1] + (goal[1] - position[1]) * i / count, heading)
                for i in range(1, count + 1)]

    def _orbit_route(self, position, target, heading):
        start = math.atan2(position[1] - target[1], position[0] - target[0])
        route = []
        for i in range(1, 17):
            angle = start + i * math.tau / 16
            next_xy = (target[0] + ORBIT_RADIUS_M * math.cos(angle),
                       target[1] + ORBIT_RADIUS_M * math.sin(angle))
            # Keep yaw constant while traveling. The separate near-target yaw
            # command in a prior run caused large horizontal drift and a fall.
            route.append(self._move(*next_xy, heading))
        return route

    def propose_action(self, mission, perception, history):
        del mission, history
        state = perception.observation
        if state.last_action_ok is False:
            raise RuntimeError(f"Flight action failed: {state.last_action_message}")
        if not state.airborne:
            return ProposedAction(ActionName.TAKEOFF, {"height": 0.5})
        if self.state.phase == "scan":
            if perception.target_visible and perception.target_bearing_rad is not None:
                self.state.phase = "aligned"
                self.state.align_attempts += 1
                return self._move(state.position[0], state.position[1],
                                  perception.heading_rad + perception.target_bearing_rad)
            if self.state.scan_index < len(SCAN_HEADINGS):
                yaw = SCAN_HEADINGS[self.state.scan_index]
                self.state.scan_index += 1
                return self._move(state.position[0], state.position[1], yaw)
            self.state.phase = "return"
        if self.state.phase == "aligned":
            if not perception.target_visible:
                self.state.phase = "scan"
                return self.propose_action(None, perception, [])
            bearing = perception.target_bearing_rad or 0.0
            distance = perception.front_range_m
            if (distance is None or not 0.15 < distance < 3.5) and self.state.align_attempts < 3:
                self.state.align_attempts += 1
                return self._move(state.position[0], state.position[1],
                                  perception.heading_rad + bearing)
            if distance is None or not 0.15 < distance < 3.5:
                raise RuntimeError("MedKit visible but forward range did not intersect it")
            heading = perception.heading_rad
            self.state.target_xy = (state.position[0] + (distance + 0.04) * math.cos(heading),
                                    state.position[1] + (distance + 0.04) * math.sin(heading))
            self.state.route = self._approach_route(state.position, self.state.target_xy, heading)
            self.state.phase = "approach"
        if self.state.phase == "approach":
            if self.state.route:
                return self.state.route.pop(0)
            self.state.route = self._orbit_route(state.position, self.state.target_xy,
                                                  perception.heading_rad)
            self.state.phase = "orbit"
        if self.state.phase == "orbit":
            if self.state.route:
                return self.state.route.pop(0)
            self.state.phase = "inspect"
            # The orbit observation omitted the camera. Hold position for one
            # step so inspection receives a new image before judging visibility.
            return self._move(state.position[0], state.position[1], perception.heading_rad)
        if self.state.phase == "inspect":
            if not perception.target_visible:
                raise RuntimeError("MedKit not visible after the orbit; inspection is unconfirmed")
            self.state.phase = "confirm"
            return ProposedAction(ActionName.INSPECT_LOCATION, {"target": "MedKit"})
        if self.state.phase == "confirm":
            if not perception.target_confirmed:
                raise RuntimeError("Visual inspection was not confirmed")
            self.state.phase = "reorient_home"
        if self.state.phase == "reorient_home":
            self.state.phase = "return"
            return self._move(state.position[0], state.position[1], 0.0)
        if self.state.phase == "return":
            if math.dist(state.position[:2], state.home_position[:2]) > 0.10:
                return ProposedAction(ActionName.RETURN_HOME)
            return ProposedAction(ActionName.LAND)
        raise RuntimeError(f"Unknown search phase: {self.state.phase}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-python", default="/mnt/c/Python313/python.exe")
    parser.add_argument("--output", type=Path, default=Path("results/medkit-search.json"))
    args = parser.parse_args()
    backend = CrazySimAdapter(camera_url="http://127.0.0.1:8090/frame.jpg",
                              move_speed=0.10, front_range=True, record_trace=True,
                              t350_stable=True)
    model = SmolVLMTrial(args.windows_python)
    state = SearchState()
    limits = SafetyLimits(min_x=-0.2, max_x=2.0, min_y=-2.0, max_y=2.0,
                          min_altitude=0.3, max_altitude=0.8,
                          max_move_per_action=0.35, home_tolerance=0.2)
    try:
        perception_provider = SearchPerceptionProvider(model, backend, state)
        run = AgentRun(PlannerAgent(SearchPlannerProvider(state)),
                       PerceptionAgent(perception_provider),
                       CrazyflieTools(backend), SafetyGate(limits))
        result = run.execute(Mission("Find the MedKit within the search region, orbit it, and return home.",
                                     max_steps=50, timeout_seconds=900))
        payload = result.to_dict()
        payload.update({"model_calls": model.calls, "estimated_target_xy": state.target_xy,
                         "search_region_m": {"x": [-0.2, 2.0], "y": [-2.0, 2.0], "z": [0.3, 0.8]},
                        "orbit_radius_m": ORBIT_RADIUS_M,
                        "flight_trace": backend.flight_trace,
                        "controller_trace": backend.controller_trace})
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        if perception_provider.inspect_image:
            args.output.with_suffix(".inspect.jpg").write_bytes(perception_provider.inspect_image)
        print(f"{result.status}: {result.summary}; phase={state.phase}; "
              f"estimated target={state.target_xy}; saved {args.output}", flush=True)
        if result.status != "success":
            raise SystemExit(1)
    finally:
        backend.close()


if __name__ == "__main__":
    main()
