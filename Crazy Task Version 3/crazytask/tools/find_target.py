"""Confirm a target via direct survey and regional fallback."""

import numpy as np

from crazytask.agent.qwen_client import choose_region
from crazytask.search.region_search import make_regions
from crazytask.search.search_methods import do_initial_scan, first_lookaround, inspect_region


def find_target(cf, goal, instruction, bounds, scan_height):
    cf.target_class = goal.target
    cf.hit_points_by_class.pop(goal.target, None)
    cf.target_position = None
    cf.object_found = False
    cf.searching_flag = True
    try:
        print(f"Direct survey for {goal.target}", flush=True)
        first_lookaround(cf)
        if not cf.object_found:
            do_initial_scan(cf, cf.octree, 0.65, 2.0, scan_height, scan_type="wall")
        tried = []
        for _ in range(6):
            if cf.object_found:
                print("Region fallback skipped: target already confirmed", flush=True)
                break
            regions = make_regions(cf.cluster_and_average(), tried, cf.get_position(), goal.helpers)
            choice = choose_region(regions, instruction, goal.helpers)
            if choice is None or cf.object_found:
                break
            region_id, focus = choice
            members = regions[region_id]
            # Point the camera at the group rather than checking each landmark separately.
            center = np.mean([point for _, point in members], axis=0)
            print(f"Inspecting R{region_id}: {members}", flush=True)
            tried.extend(point for _, point in members)
            inspect_region(cf, center if len(members) > 1 else np.array(focus),
                           *bounds, scan_height)
        if cf.target_position is None:
            return {"ok": False, "reason": "Survey and available inspections did not confirm target"}
        return {"ok": True, "position": list(cf.target_position)}
    finally:
        cf.searching_flag = False
