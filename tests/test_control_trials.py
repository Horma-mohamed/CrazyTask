"""Checks for the scripted control experiment and arrival conditions."""

import threading
import unittest
from unittest.mock import patch

from crazytask.control_trials import flight_metrics, waypoints
from crazytask.simulators.crazysim_adapter import CrazySimAdapter


class ControlTrialTests(unittest.TestCase):
    def test_every_movement_route_returns_home(self):
        for maneuver in ("straight", "lateral", "reversal", "square", "circle"):
            with self.subTest(maneuver=maneuver):
                route = waypoints(maneuver)
                self.assertEqual(route[-1], (0, 0, 0.5))
                self.assertTrue(all(0 <= x <= 0.7 and -0.35 <= y <= 0.5 and z == 0.5
                                    for x, y, z in route))
        self.assertEqual(len(waypoints("circle")), 16)

    def test_metrics_exclude_landing_and_detect_tumble(self):
        trace = [{"stateEstimate.z": 0.5, "supervisor.info": 30, "motor.m1": 30000,
                  "measured_speed_mps": 0.1},
                 {"stateEstimate.z": 0.16, "supervisor.info": 62, "motor.m1": 0,
                  "measured_speed_mps": 0.2},
                 {"stateEstimate.z": 0.02, "supervisor.info": 30, "motor.m1": 0,
                  "measured_speed_mps": 0.1}]
        metrics = flight_metrics(trace, 0, 2)
        self.assertEqual(metrics["minimum_altitude_m"], 0.16)
        self.assertEqual(metrics["tumble_or_lock_samples"], 1)
        self.assertEqual(metrics["samples"], 2)

    def test_arrival_does_not_accept_a_fast_waypoint_crossing(self):
        adapter = object.__new__(CrazySimAdapter)
        adapter.command_timeout = 0.05
        adapter.telemetry = {"supervisor.info": 30}
        adapter._position_lock = threading.Lock()
        adapter._measured_speed = 0.2
        adapter._current_position = lambda: (0.5, 0, 0.5)
        with patch("crazytask.simulators.crazysim_adapter.time.sleep"):
            with self.assertRaises(TimeoutError):
                adapter._wait_for_position(lambda position: position[0] == 0.5,
                                           maximum_speed=0.08, timeout=0.05)


if __name__ == "__main__":
    unittest.main()
