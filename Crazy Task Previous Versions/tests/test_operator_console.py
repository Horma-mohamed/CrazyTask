"""Tests for LLM command parsing, direction handling, and local flight checks."""

import unittest
from unittest.mock import patch

from crazytask.core.models import ActionName
from crazytask.operator_console import OperatorConsole
from crazytask.providers.operator_llm import HTTPCommandProvider, OperatorDecision
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.tools.crazyflie_tools import CrazyflieTools


class OperatorConsoleTests(unittest.TestCase):
    def setUp(self):
        self.sim = MockCrazyflieSimulator()
        self.provider = HTTPCommandProvider("http://local", "test")
        self.console = OperatorConsole(self.provider, CrazyflieTools(self.sim))

    def test_text_command_moves_only_after_takeoff(self):
        with patch.object(self.provider, "interpret", side_effect=[
            OperatorDecision("Taking off", self._action("takeoff", {"height": 0.5})),
            OperatorDecision("Moving right", self._action("move_to_waypoint", {"x": 0.4, "y": 0, "z": 0.5})),
        ]):
            self.assertIn("Executed", self.console.handle("take off to half a meter"))
            self.assertIn("Executed", self.console.handle("move right 0.4 meters"))
        self.assertEqual(self.sim.position, (0.4, 0.0, 0.5))

    def test_unsafe_move_is_rejected(self):
        with patch.object(self.provider, "interpret", return_value=OperatorDecision(
                "Moving", self._action("move_to_waypoint", {"x": 1, "y": 0, "z": 0.5}))):
            self.assertIn("Rejected", self.console.handle("move right"))
        self.assertEqual(self.sim.position, (0, 0, 0))

    def test_recovery_lands_without_llm(self):
        self.sim.airborne = True
        self.sim.position = (0.5, 0, 0.5)
        self.console.recover()
        self.assertFalse(self.sim.airborne)
        self.assertEqual(self.sim.position, (0, 0, 0))

    def test_provider_validates_action_schema(self):
        with patch("crazytask.providers.operator_llm.request_json", return_value={
                "reply": "Moving", "action": {"name": "move_to_waypoint", "arguments": {"x": 0.4, "y": 0, "z": 0.5}}}):
            decision = self.provider.interpret("move right 0.4", self.sim.observe("MedKit"), [])
        self.assertEqual(decision.action.name, ActionName.MOVE_TO_WAYPOINT)
        with patch("crazytask.providers.operator_llm.request_json", return_value={
                "reply": "Done", "action": {"name": "complete", "arguments": {}}}):
            with self.assertRaisesRegex(RuntimeError, "only supervised"):
                self.provider.interpret("done", self.sim.observe("MedKit"), [])

    @staticmethod
    def _action(name, arguments):
        from crazytask.core.models import ProposedAction
        return ProposedAction(ActionName(name), arguments)


if __name__ == "__main__":
    unittest.main()
