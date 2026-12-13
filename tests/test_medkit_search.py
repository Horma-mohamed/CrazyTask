"""Geometry checks for the bounded MedKit search; no simulator is required."""

import base64
from io import BytesIO
import math
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

from crazytask.core.models import Observation, PerceptionSnapshot
from crazytask.medkit_scene import make_scene
from crazytask.medkit_search_trial import (ORBIT_RADIUS_M, SearchPerceptionProvider,
                                          SearchPlannerProvider, SearchState, marker_bearing)


class MedKitSearchGeometryTests(unittest.TestCase):
    def test_scene_moves_target_without_changing_template(self):
        template = Path("missions/smolvlm_scene.xml")
        original = template.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "left.xml"
            make_scene(template, output, 0.8, 1.0)
            medkit = ET.parse(output).find(".//body[@name='medkit']")
            self.assertEqual(medkit.attrib["pos"], "0.8000 1.0000 0.55")
        self.assertEqual(template.read_bytes(), original)

    def test_marker_bearing_uses_image_position(self):
        image = Image.new("RGB", (160, 120), (20, 20, 20))
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 50, 40, 70), fill="white")
        stream = BytesIO()
        image.save(stream, format="JPEG", quality=100)
        uri = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode()
        self.assertGreater(marker_bearing(uri), 0.0)

    def test_orbit_is_closed_and_each_step_is_within_movement_limit(self):
        planner = SearchPlannerProvider(SearchState())
        target = (0.8, 1.0)
        start = (target[0] - ORBIT_RADIUS_M, target[1], 0.5)
        route = planner._orbit_route(start, target, heading=0.0)
        previous = start[:2]
        self.assertEqual(len(route), 16)
        for action in route:
            point = (action.arguments["x"], action.arguments["y"])
            self.assertLess(math.dist(previous, point), 0.35)
            self.assertAlmostEqual(math.dist(point, target), ORBIT_RADIUS_M)
            self.assertAlmostEqual(action.arguments["yaw_rad"], 0.0)
            previous = point
        self.assertLess(math.dist(previous, start[:2]), 1e-9)

    def test_camera_is_only_required_for_visual_decisions(self):
        state = SearchState()
        provider = SearchPerceptionProvider(None, None, state)
        self.assertTrue(provider.needs_image())
        state.phase = "orbit"
        self.assertFalse(provider.needs_image())
        state.phase = "inspect"
        self.assertTrue(provider.needs_image())

    def test_orbit_transition_waits_for_a_fresh_inspection_image(self):
        state = SearchState(phase="orbit", target_xy=(0.8, 1.0))
        planner = SearchPlannerProvider(state)
        observation = Observation((0.2, 0.5, 0.5), (0.0, 0.0, 0.0), True,
                                  "MedKit", None, False, True, "waypoint reached")
        perception = PerceptionSnapshot(observation, "camera intentionally skipped",
                                        heading_rad=0.8)
        action = planner.propose_action(None, perception, [])
        self.assertEqual(action.name.value, "move_to_waypoint")
        self.assertEqual(state.phase, "inspect")
        self.assertTrue(SearchPerceptionProvider(None, None, state).needs_image())


if __name__ == "__main__":
    unittest.main()
