"""Run the validated mission and recover the simulator on exit."""

import json
import os
from threading import Thread

import rclpy
from rclpy.executors import MultiThreadedExecutor
from crazyflie_py import Crazyswarm

from crazytask.agent.planner_agent import choose_next, plan_mission
from crazytask.flight.crazyflie_object import CrazyflieObject
from crazytask.flight.landing import approach, descend_and_verify, floor_column_free
from crazytask.mapping.octomap_tools import OctoMap
from crazytask.search.search_methods import get_wall_and_center
from crazytask.tools.find_target import find_target
from crazytask.tools.land_beside import land_beside
from run_simulation.timing import Timer


SCAN_HEIGHT = 2.4


def land_at_launch(cf, launch_xy):
    if not floor_column_free(cf.octree, launch_xy, SCAN_HEIGHT):
        return False
    return approach(cf, launch_xy, SCAN_HEIGHT) and descend_and_verify(cf, launch_xy)


def run_mission(root):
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
                outcome = find_target(cf, goal, instruction, (lower, upper), SCAN_HEIGHT)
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
