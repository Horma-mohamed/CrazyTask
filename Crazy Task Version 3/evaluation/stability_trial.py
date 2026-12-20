"""Viewer diagnostics for the dedicated single-vehicle Gazebo container."""
import csv
import math
import os
import threading
import time
from pathlib import Path

import numpy as np
import rclpy
from crazyflie_py import Crazyswarm
from crazyflie_py.uav_trajectory import Trajectory
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Image
from yolo_ros_msgs.msg import BoundingBoxes
from crazytask.flight.create_trajectory import create_polynomial_trajectory_from_points

trial = os.environ['UAV_TRIAL']
stem = Path('.local') / os.environ['UAV_RUN']
swarm = Crazyswarm()
cf = swarm.allcfs.crazyflies[0]
node = rclpy.create_node("flight_measurements")
latest = {}
counts = {'camera': 0, 'detector': 0}


def record(msg):
    pose = msg.pose.pose
    p, q = pose.position, pose.orientation
    yaw = math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
    stamp = msg.header.stamp
    latest['actual'] = (time.monotonic(), stamp.sec + stamp.nanosec*1e-9,
                        p.x, p.y, p.z, yaw)


def estimate(msg):
    latest['estimate'] = (time.monotonic(), msg.pose.position.z)


node.create_subscription(Odometry, '/truth', record, 1)
node.create_subscription(PoseStamped, '/cf_1/pose', estimate, 1)
node.create_subscription(Image, '/cf_1/image', lambda m: counts.update(camera=counts['camera']+1), 1)
node.create_subscription(BoundingBoxes, '/yolo/detections', lambda m: counts.update(detector=counts['detector']+1), 1)
executor = rclpy.executors.SingleThreadedExecutor()
executor.add_node(node)
import atexit
worker = threading.Thread(target=executor.spin, daemon=True)
worker.start()


@atexit.register
def shutdown():
    executor.shutdown(timeout_sec=2)
    worker.join(timeout=2)
    node.destroy_node()
    if rclpy.ok():
        rclpy.shutdown()
deadline = time.monotonic()+60
while time.monotonic() < deadline:
    if ('actual' in latest and 'estimate' in latest and
            abs(latest['actual'][2]-2)<.05 and abs(latest['actual'][3]-8)<.05 and
            abs(latest['actual'][4]) < .06 and
            (trial == 'hover' or counts['camera']) and
            (trial != 'trajectory' or counts['detector'])):
        break
    time.sleep(.1)
else:
    raise RuntimeError(f'Missing preflight measurements {latest} {counts}')

height = 2.4
start = time.monotonic()
origin = latest['actual'][1]
with stem.with_suffix('.csv').open('w', buffering=1) as log:
    writer = csv.writer(log)
    writer.writerow(['phase','wall_s','sim_s','x','y','z','yaw','estimate_z','estimate_age','frames','detections'])

    def observe(phase, duration):
        begin = latest['actual'][1]
        clock = time.monotonic()
        print(phase, duration, flush=True)
        while True:
            now = time.monotonic()
            arrival, sim, x, y, z, yaw = latest['actual']
            measured, ez = latest['estimate']
            writer.writerow([phase, *[round(v,5) for v in (now-start, sim-origin,x,y,z,yaw,ez,now-measured)],*counts.values()])
            if now-arrival > 5 or now-measured > 5 or now-clock > 180:
                raise RuntimeError('Telemetry or simulator timeout')
            if phase not in ('takeoff','landing') and (z < .2 or z > 3.45 or math.hypot(x-2,y-8)>1.6):
                raise RuntimeError('Excursion outside test area')
            if (sim-begin if os.getenv("UAV_SYNC") == '1' else now-clock) >= duration:
                print('End', phase, latest, counts, flush=True)
                return
            rclpy.spin_once(swarm.allcfs, timeout_sec=.04)
            time.sleep(.015)

    cf.takeoff(targetHeight=height, duration=5.0)
    observe('takeoff', 6)
    observe('hover', 9)
    if trial == 'rotate':
        cf.goTo(np.array([2.,8.,height]), -1.57, 5.)
        observe('rotate', 6)
        observe('hold', 3)
    if trial == 'trajectory':
        pts = np.array([[2.,8.,height],[2.3,8.,height],[2.6,8.,height]])
        path = str(stem.with_suffix('.poly.csv'))
        create_polynomial_trajectory_from_points(pts,.15,path,start_yaw=0.)
        traj = Trajectory()
        traj.loadcsv(path)
        cf.uploadTrajectory(0,0,traj)
        observe('upload', 1.5)
        cf.startTrajectory(0,timescale=2.,relative=False)
        observe('trajectory', 8)
        observe('hold', 3)
    cf.land(targetHeight=.04,duration=5.)
    observe('landing', 7)
print('Trial complete')
