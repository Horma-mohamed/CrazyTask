"""Map-checked floor approach and touchdown verification in the Gazebo room."""
import math
import numpy as np

from path_planning import a_star_path_planning, line_of_sight_free


def floor_column_free(octree, xy, altitude):
    # The bundled room has a flat floor at z=0. Sample above it up to the approach.
    # Keep a 30 cm XY radius clear of the target's furniture and other obstacles.
    for level in np.arange(0.07, altitude + 0.05, 0.08):
        for dx, dy in ((0, 0), (0.22, 0), (-0.22, 0), (0, 0.22), (0, -0.22),
                       (0.16, 0.16), (-0.16, 0.16), (0.16, -0.16), (-0.16, -0.16)):
            if not octree.is_free_with_clearance(xy[0] + dx, xy[1] + dy, level,
                                                  clearance=0.045):
                return False
    return True


def landing_sites(octree, target, bounds, current, altitude):
    lower, upper = bounds
    for radius in (0.65, 0.85, 1.05, 1.25):
        ring = [(target[0] + radius * math.cos(a), target[1] + radius * math.sin(a))
                for a in np.arange(16) * math.pi / 8]
        for xy in sorted(ring, key=lambda point: math.dist(point, current[:2])):
            if (all(lower[i] + 0.4 <= xy[i] <= upper[i] - 0.4 for i in range(2))
                    and floor_column_free(octree, xy, altitude)):
                yield xy


def approach(cf, xy, altitude):
    goal = np.array([*xy, altitude])
    start = np.array(cf.get_position())
    if line_of_sight_free(start, goal, cf.octree, clearance=0.32, step=0.08):
        path = [goal]
    else:
        path = a_star_path_planning(start, goal, cf.octree, resolution=0.25,
                                    max_iterations=20000, clearance=0.32)
        if path is None:
            return False
        path = [*path, goal]
    for waypoint in path:
        current = np.array(cf.get_position())
        distance = np.linalg.norm(waypoint - current)
        if distance < 0.12:
            continue
        if not line_of_sight_free(current, waypoint, cf.octree, clearance=0.32, step=0.08):
            return False
        duration = max(2.0, distance / 0.45)
        cf.drone.goTo(waypoint, cf.camera_yaw, duration)
        cf.timeHelper.sleep(duration + 0.6)
        if np.linalg.norm(waypoint - np.array(cf.get_position())) > 0.22:
            return False
    return np.linalg.norm(goal - np.array(cf.get_position())) <= 0.20


def descend_and_verify(cf, xy):
    print(f"Landing command at floor site {list(xy)}", flush=True)
    cf.drone.land(targetHeight=0.04, duration=4.0)
    cf.timeHelper.sleep(5.0)
    samples = []
    for _ in range(3):
        cf.timeHelper.sleep(0.3)
        samples.append(cf.get_position())
    print(f"Touchdown samples: {samples}", flush=True)
    return all(-0.03 <= pose[2] <= 0.12 and math.dist(pose[:2], xy) <= 0.20
               for pose in samples) and max(p[2] for p in samples) - min(p[2] for p in samples) < 0.04


def land_beside(cf, target, bounds, altitude):
    for xy in landing_sites(cf.octree, target, bounds, cf.get_position(), altitude):
        if approach(cf, xy, altitude):
            return {"ok": descend_and_verify(cf, xy), "site": list(xy),
                    "target_offset_m": round(math.dist(xy, target[:2]), 2)}
    return {"ok": False, "reason": "No reachable clear floor approach beside target"}
