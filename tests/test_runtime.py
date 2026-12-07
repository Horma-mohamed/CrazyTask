"""Regression checks for model transport, sensor failure, and action validation."""

import io
import json
import unittest
from unittest.mock import patch

from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import ActionName, Mission, ProposedAction
from crazytask.harness.agent_run import AgentRun
from crazytask.providers.mock_perception import MockPerceptionProvider
from crazytask.providers.mock_planner import MockPlannerProvider
from crazytask.providers.transport import request_json
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.simulators.crazysim_adapter import CrazySimAdapter
from crazytask.tools.crazyflie_tools import CrazyflieTools


class RuntimeTests(unittest.TestCase):
    def test_tumbled_simulator_ends_arrival_wait(self):
        adapter = object.__new__(CrazySimAdapter)
        adapter.telemetry = {"supervisor.info": 32}
        adapter.command_timeout = 25
        with self.assertRaisesRegex(RuntimeError, "tumbled"):
            adapter._wait_for_position(lambda position: True)

    def test_camera_failure_recovers_airborne_run(self):
        simulator = MockCrazyflieSimulator()
        simulator.execute(ProposedAction(ActionName.TAKEOFF, {"height": 0.5}), "MedKit")
        observe = simulator.observe

        def broken_camera(target, *, include_image=True):
            if include_image:
                raise RuntimeError("camera disconnected")
            return observe(target, include_image=False)

        with patch.object(simulator, "observe", side_effect=broken_camera):
            result = AgentRun(PlannerAgent(MockPlannerProvider()), PerceptionAgent(MockPerceptionProvider()),
                              CrazyflieTools(simulator)).execute(Mission("Find MedKit"))
        self.assertEqual(result.status, "perception_error")
        self.assertFalse(observe("MedKit").airborne)
        self.assertTrue(any(event.kind == "safe_recovery" for event in result.events))
        self.assertTrue(any(event.kind == "safe_land" for event in result.events))

    def test_unknown_action_rejected(self):
        state = MockCrazyflieSimulator().observe("MedKit")
        approved, _ = SafetyGate().validate(ProposedAction("unknown"), state)
        self.assertFalse(approved)

    def test_chat_transport_sends_image_as_image(self):
        response = io.BytesIO(json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}]}).encode())
        with patch("crazytask.providers.transport.urlopen", return_value=response) as open_url:
            result = request_json("http://localhost/v1/chat/completions", "", {
                "model": "vision", "instructions": "Describe the image",
                "image_data_uri": "data:image/png;base64,AAAA"}, 3, "chat")
        body = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(body["messages"][1]["content"][1]["type"], "image_url")
        self.assertTrue(result["ok"])

    def test_malformed_chat_response_is_recordable_error(self):
        with patch("crazytask.providers.transport.urlopen", return_value=io.BytesIO(b'{}')):
            with self.assertRaises(RuntimeError):
                request_json("http://localhost/v1/chat/completions", "", {
                    "model": "planner", "instructions": "Choose a tool"}, 3, "chat")


if __name__ == "__main__":
    unittest.main()
