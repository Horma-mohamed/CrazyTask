#!/usr/bin/env python3
import json
import os
from pathlib import Path
from threading import Thread

import numpy as np
import rclpy
from rclpy.executors import MultiThreadedExecutor
from crazyflie_py import Crazyswarm

from crazyflie_object import CrazyflieObject
from LLM_tools import choose_region
from mission_landing import approach, descend_and_verify, floor_column_free, land_beside
from mission_plan import choose_next, plan_mission
from octomap_tools import OctoMap
from region_search import make_regions
from search_methods import do_initial_scan, first_lookaround, get_wall_and_center, inspect_region
from timer_tool import Timer

SCAN_HEIGHT = 2.4


def find_target(cf, goal, instruction, bounds):
    cf.target_class = goal.target
    cf.hit_points_by_class.pop(goal.target, None)
    cf.target_position = None
    cf.object_found = False
    cf.searching_flag = True
    try:
        print(f"Direct survey for {goal.target}", flush=True)
        first_lookaround(cf)
        if not cf.object_found:
            do_initial_scan(cf, cf.octree, 0.65, 2.0, SCAN_HEIGHT, scan_type="wall")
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
                           *bounds, SCAN_HEIGHT)
        if cf.target_position is None:
            return {"ok": False, "reason": "Survey and available inspections did not confirm target"}
        return {"ok": True, "position": list(cf.target_position)}
    finally:
        cf.searching_flag = False


def land_at_launch(cf, launch_xy):
    if not floor_column_free(cf.octree, launch_xy, SCAN_HEIGHT):
        return False
    return approach(cf, launch_xy, SCAN_HEIGHT) and descend_and_verify(cf, launch_xy)


def main(root):
    instruction = os.environ.get("UAV_TARGET", "Find my computer mouse.").strip()
    if not instruction:
        raise ValueError("Provide a nonempty search instruction in UAV_TARGET")
    print(f"User: {instruction}", flush=True)
    goals = plan_mission(instruction)
    octree = OctoMap()
    octree.load_octomap(str(root / "data/crazysim_octomap.bt"))
    _, lower, upper, _ = get_wall_and_center(octree.octree, SCAN_HEIGHT)
    swarm = Crazyswarm()
    cf = CrazyflieObject(str(root / "config/camera_params.yaml"), octree,
                         goals[0].target, Timer(), swarm=swarm)
    executor = MultiThreadedExecutor()
    executor.add_node(cf)
    thread = Thread(target=executor.spin, daemon=True)
    thread.start()
    launch_xy = None
    airborne = False
    outcomes = []
    found = {}
    completed = False
    try:
        cf.timeHelper.sleep(1.0)
        if cf.camera_origin_world is None:
            raise RuntimeError("No position telemetry before takeoff")
        launch_xy = cf.get_position()[:2]
        print(f"Launch position: {launch_xy}", flush=True)
        for goal in goals:
            if goal.action == "find":
                if not airborne:
                    cf.drone.takeoff(targetHeight=SCAN_HEIGHT, duration=5.0)
                    airborne = True
                    cf.timeHelper.sleep(9.0)
                    if abs(cf.get_position()[2] - SCAN_HEIGHT) > 0.30:
                        raise RuntimeError("Takeoff altitude was not reached")
                outcome = find_target(cf, goal, instruction, (lower, upper))
                if outcome["ok"]:
                    found[goal.target] = outcome["position"]
            elif airborne:
                outcome = land_beside(cf, found[goal.target], (lower, upper), SCAN_HEIGHT)
                if outcome["ok"] or cf.get_position()[2] <= 0.12:
                    airborne = False
            else:
                outcome = {"ok": False, "reason": "Drone is already on the ground"}
            outcomes.append({"action": goal.action, "target": goal.target, **outcome})
            print("Subgoal outcome:", json.dumps(outcomes[-1]), flush=True)
            decision = choose_next(instruction, goals, outcomes)
            if decision == "abort":
                break
            if decision == "finish":
                completed = True
                break
    finally:
        try:
            if airborne and launch_xy is not None:
                print("Finishing flight: returning to launch for floor landing", flush=True)
                if not land_at_launch(cf, launch_xy):
                    print("Recovery landing could not be verified", flush=True)
                    completed = False
                else:
                    print("Recovery touchdown verified.", flush=True)
        finally:
            executor.shutdown(timeout_sec=2.0)
            thread.join(timeout=2.0)
            cf.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()
    print("Mission complete." if completed else "Mission ended with unfinished goals.", flush=True)
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parents[1]))
