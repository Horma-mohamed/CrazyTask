"""Deterministic planner policy for harness development (no LLM call)."""

from __future__ import annotations

from crazytask.core.models import ActionName, Mission, PerceptionSnapshot, ProposedAction


class MockPlannerProvider:
    def propose_action(self, mission: Mission, perception: PerceptionSnapshot, history: list[dict]) -> ProposedAction:
        observation = perception.observation
        # Choose the first unfinished mission phase from the current mock observation.
        if not observation.airborne:
            return ProposedAction(ActionName.TAKEOFF, {"height": 0.5}, "Begin the mission.")
        if not perception.target_confirmed:
            if perception.estimated_target_position is None:
                if observation.position[:2] != observation.home_position[:2]:
                    return ProposedAction(ActionName.RETURN_HOME, {}, "Target is absent; return safely.")
                return ProposedAction(ActionName.LAND, {}, "Target is absent; land safely.")
            if observation.position[:2] != perception.estimated_target_position[:2]:
                return ProposedAction(
                    ActionName.MOVE_TO_WAYPOINT,
                    {"x": perception.estimated_target_position[0], "y": perception.estimated_target_position[1], "z": 0.5},
                    "Visit the scenario's target landmark.",
                )
            return ProposedAction(ActionName.INSPECT_LOCATION, {"target": mission.target_name}, "Inspect the target landmark.")
        if observation.position[:2] != observation.home_position[:2]:
            return ProposedAction(ActionName.RETURN_HOME, {}, "Return to the launch location.")
        return ProposedAction(ActionName.LAND, {}, "Land at home.")
