"""Mission input and the local tool gate have separate, deterministic checks."""

import unittest

from crazytask.agents.mission_parser import MissionParseError, MissionParser
from crazytask.core.models import ActionName, ProposedAction
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator


class MissionInputTests(unittest.TestCase):
    def test_valid_mission_keeps_operator_goal_and_limits(self):
        mission = MissionParser().parse("  Find MedKit and return.  ", target_name="MedKit", max_steps=6)
        self.assertEqual(mission.text, "Find MedKit and return.")
        self.assertEqual(mission.max_steps, 6)

    def test_empty_mission_is_rejected(self):
        with self.assertRaises(MissionParseError):
            MissionParser().parse("   ")


class SafetyGateTests(unittest.TestCase):
    def setUp(self):
        self.simulator = MockCrazyflieSimulator()
        self.gate = SafetyGate()

    def test_rejects_movement_before_takeoff(self):
        action = ProposedAction(ActionName.MOVE_TO_WAYPOINT, {"x": 1, "y": 0, "z": 0.5})
        approved, _ = self.gate.validate(action, self.simulator.observe("MedKit"))
        self.assertFalse(approved)

    def test_rejects_waypoint_outside_envelope(self):
        self.simulator.execute(ProposedAction(ActionName.TAKEOFF, {"height": 0.5}), "MedKit")
        action = ProposedAction(ActionName.MOVE_TO_WAYPOINT, {"x": 4, "y": 0, "z": 0.5})
        approved, _ = self.gate.validate(action, self.simulator.observe("MedKit"))
        self.assertFalse(approved)

    def test_landing_requires_home(self):
        self.simulator.execute(ProposedAction(ActionName.TAKEOFF, {"height": 0.5}), "MedKit")
        self.simulator.execute(ProposedAction(ActionName.MOVE_TO_WAYPOINT, {"x": 1, "y": 0, "z": 0.5}), "MedKit")
        approved, _ = self.gate.validate(ProposedAction(ActionName.LAND), self.simulator.observe("MedKit"))
        self.assertFalse(approved)


if __name__ == "__main__":
    unittest.main()
