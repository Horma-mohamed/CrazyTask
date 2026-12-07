"""Exercise planner/perception handoff, tool execution, and recovery without models."""

import unittest

from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import ActionName, Mission, ProposedAction
from crazytask.harness.agent_run import AgentRun
from crazytask.providers.mock_perception import MockPerceptionProvider
from crazytask.providers.mock_planner import MockPlannerProvider
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.tools.crazyflie_tools import CrazyflieTools


class AgentLoopTests(unittest.TestCase):
    def run_mission(self, simulator, planner=None):
        run = AgentRun(PlannerAgent(planner or MockPlannerProvider()),
                       PerceptionAgent(MockPerceptionProvider()), CrazyflieTools(simulator))
        return run.execute(Mission("Find MedKit and return home"))

    def test_target_mission_executes_tools_and_lands_home(self):
        simulator = MockCrazyflieSimulator()
        result = self.run_mission(simulator)
        actions = [event.data["name"] for event in result.events if event.kind == "action_executed"]
        self.assertEqual(result.status, "success")
        self.assertEqual(actions, ["takeoff", "move_to_waypoint", "inspect_location", "return_home", "land"])
        self.assertFalse(simulator.airborne)
        self.assertEqual(simulator.position[:2], simulator.home_position[:2])

    def test_absent_target_finishes_incomplete(self):
        result = self.run_mission(MockCrazyflieSimulator(target_position=None))
        self.assertEqual(result.status, "incomplete")

    def test_rejected_action_never_reaches_simulator(self):
        class UnsafePlanner:
            def propose_action(self, mission, perception, history):
                return ProposedAction(ActionName.MOVE_TO_WAYPOINT, {"x": 99, "y": 0, "z": 0.5})

        simulator = MockCrazyflieSimulator()
        result = self.run_mission(simulator, UnsafePlanner())
        self.assertEqual(result.status, "step_limit")
        self.assertFalse(simulator.airborne)
        self.assertTrue(any(event.kind == "action_rejected" for event in result.events))
        self.assertFalse(any(event.kind == "action_executed" for event in result.events))

    def test_provider_failure_returns_home_before_landing(self):
        class FailingPlanner:
            def propose_action(self, mission, perception, history):
                raise RuntimeError("provider unavailable")

        simulator = MockCrazyflieSimulator(position=(1, 0, 0.5), airborne=True)
        result = self.run_mission(simulator, FailingPlanner())
        recovery = [event.kind for event in result.events if event.kind.startswith("safe_")]
        self.assertEqual(result.status, "provider_error")
        self.assertEqual(recovery, ["safe_recovery", "safe_land"])
        self.assertEqual(simulator.position, simulator.home_position)


if __name__ == "__main__":
    unittest.main()
