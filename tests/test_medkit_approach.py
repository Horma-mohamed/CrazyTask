import unittest
from unittest.mock import Mock, patch

from crazytask.diagnostics import approach_waypoint, verify_clearance


class ApproachTests(unittest.TestCase):
    def test_waypoint_tracks_surface_instead_of_fixed_world_coordinate(self):
        self.assertAlmostEqual(approach_waypoint((0.2, 0, 0.5), 0.65)["x"], 0.55)
        with self.assertRaises(ValueError):
            approach_waypoint((0, 0, 0.5), 4)

    @patch("crazytask.diagnostics.time.sleep")
    def test_movement_resets_hold(self, _sleep):
        adapter = Mock()
        adapter.approach_sample.side_effect = [
            (i / 4, (0, 0.10 if i == 8 else 0, 0.5), 0.30) for i in range(26)
        ]
        record = {}
        verify_clearance(adapter, record)
        self.assertEqual(len(record["approach_hold_samples"]), 22)
