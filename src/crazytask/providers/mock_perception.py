"""Deterministic perception backend for harness development only."""

from __future__ import annotations

from crazytask.core.models import Observation, PerceptionSnapshot


class MockPerceptionProvider:
    def analyze(self, observation: Observation) -> PerceptionSnapshot:
        at_target = (
            observation.target_position is not None
            and observation.position[:2] == observation.target_position[:2]
        )
        at_home = observation.position[:2] == observation.home_position[:2]
        visible = (observation.target_name,) if at_target else ()
        summary = (
            f"Drone is {'airborne' if observation.airborne else 'landed'} at {observation.position}. "
            f"Visible landmarks: {', '.join(visible) if visible else 'none detected'}. "
            f"Last action: {observation.last_action_message}"
        )
        return PerceptionSnapshot(
            observation=observation,
            scene_summary=summary,
            visible_landmarks=visible + (("Home",) if at_home else ()),
            target_visible=at_target,
            target_confirmed=observation.target_confirmed,
            # The mock backend uses scenario truth so the development planner can
            # exercise navigation. The cloud provider estimates from camera input.
            estimated_target_position=observation.target_position,
            confidence=1.0 if at_target or at_home else 0.7,
        )
