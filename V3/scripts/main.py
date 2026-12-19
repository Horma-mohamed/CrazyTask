#!/usr/bin/env python3
import numpy as np
import heapq
from pathlib import Path
import rclpy
from rclpy.executors import MultiThreadedExecutor
import threading
import time
import traceback

from octomap_tools import OctoMap
from path_planning import a_star_path_planning
from create_trajectory import create_polynomial_trajectory_from_points
from visualization_tools import plot_trajectory_from_csv, visualize_path_and_octomap
from timer_tool import Timer
from search_methods import *
from LLM_tools import describe_space, choose_region, define_target_object
from region_search import make_regions

from crazyflie_object import *
from crazyflie_py.uav_trajectory import Trajectory
import math



TAKEOFF_DURATION = 5.0
HOVER_DURATION = 5.0
SPEED = 0.65               # Desired velocity along the path
TIMESCALE = 2.0


def wait_for_input():
    user_input = input("Press Enter to execute trajectory or 'q' to quit: ")
    if user_input.lower() == 'q':
        exit()

def start_ros_node(node):
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    executor.spin()

def main(yaml_path, octomap_path):
    # The installed Crazyswarm constructor initializes rclpy itself.
    octomap_file = octomap_path
    octree = OctoMap()
    octree.load_octomap(octomap_file)

    LLM_searching = True
    space_scanning = False
    search_withouth_LLM = True
    first_pass = True
    timer = Timer()


    ''' ______START_______ '''

    target_description = os.environ.get("UAV_TARGET", "I cant find my computer mouse.").strip()
    if not target_description:
        raise ValueError("Provide a nonempty search instruction in UAV_TARGET")

    print(f"User: {target_description}")
    target_class, helpers = define_target_object(target_description)
    print(f"The target object is a {target_class}")
    scan_height = 2.4   # Height on which the wall is scanned

    cf = None
    try:
        swarm = Crazyswarm()
        cf = CrazyflieObject(yaml_path, octree, target_class, timer, swarm=swarm)
        centroid, min_point, max_point, wall_points = get_wall_and_center(octree.octree, scan_height)
        cf.space_scanning = space_scanning

        # Run in background
        ros_thread = threading.Thread(target=start_ros_node, args=(cf,), daemon=True)
        ros_thread.start()
        cf.drone.takeoff(targetHeight=scan_height, duration=TAKEOFF_DURATION)
        cf.timeHelper.sleep(TAKEOFF_DURATION + HOVER_DURATION)

        while not cf.object_found:
            if LLM_searching:
                cf.timer.__enter__()
                cf.searching_flag = True
                first_lookaround(cf)
                if not cf.object_found:
                    do_initial_scan(cf, octree, SPEED, TIMESCALE, scan_height, scan_type='wall')
                tried = []
                for _ in range(6):
                    if cf.object_found:
                        break
                    regions = make_regions(cf.cluster_and_average(), tried, cf.get_position(), helpers)
                    focus = choose_region(regions, target_description, helpers)
                    if focus is None or cf.object_found:
                        break
                    tried.append(focus)
                    inspect_region(cf, np.array(focus), min_point, max_point, scan_height)
                break

            elif space_scanning:
                cf.space_scanning = True
                cf.searching_flag = True
                do_initial_scan(cf, octree, SPEED, TIMESCALE, scan_height, scan_type='wall', visualize=False)
                do_initial_scan(cf, octree, SPEED, TIMESCALE, scan_height, scan_type='circle', visualize=False)
                class_centers = cf.cluster_and_average()
                description = describe_space(class_centers)
                print(description)
                plot_2d_xy_clusters(class_centers, min_point, max_point, octree.top_down_map)
                cf.object_found = True
                break

            elif search_withouth_LLM:
                timer.__enter__()
                if first_pass:
                    first_pass = False
                    cf.searching_flag = True
                    first_lookaround(cf)
                    end_search = cf.check_for_object(target_class)
                    if end_search:
                        cf.object_found = True
                        timer.__exit__()
                        break

                do_initial_scan(cf, octree, SPEED, TIMESCALE, scan_height, scan_type='lawn mower', visualize=False)
                break


        cf.searching_flag = False
        print("Target confirmed." if cf.object_found else "Search ended without confirming the target.", flush=True)

        cf.drone.land(targetHeight=0.04, duration=3)
        cf.timeHelper.sleep(TAKEOFF_DURATION+3.0)

        cf.destroy_node()
        rclpy.shutdown()

    except Exception as e:
        print("Stopping...")
        print(e)
        traceback.print_exc()
        if cf is not None:
            cf.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        raise


if __name__ == "__main__":
    from pathlib import Path as FilePath
    root = FilePath(__file__).resolve().parents[1]
    yaml_path = str(root / "config/camera_params.yaml")
    octomap_path = str(root / "data/crazysim_octomap.bt")
    main(yaml_path, octomap_path)
