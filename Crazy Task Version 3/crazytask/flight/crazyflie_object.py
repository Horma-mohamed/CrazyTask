import rclpy
from rclpy.node import Node
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Path
from message_filters import Subscriber
from sensor_msgs.msg import PointCloud2
from std_msgs.msg import Header
from yolo_ros_msgs.msg import BoundingBoxes

from crazytask.perception.camera_projection import (
    camera_to_world_rotation,
    load_camera_params,
    pixel_to_3d_direction,
    xyz_array_to_pointcloud2,
)
from crazytask.perception.perception_backend import CLOUD_FRAME_MAX_AGE_NS
from tf_transformations import euler_from_quaternion
import numpy as np

from sklearn.cluster import DBSCAN
from evaluation.visualization_tools import plot_3d_clusters, plot_2d_xy_clusters
import json
import os
import time
from collections import deque
from run_simulation.timing import TrajTimer, SimulationTime


# from pycrazyswarm import Crazyswarm
from crazyflie_py import *

class CrazyflieObject(Node):
    def __init__(self, yaml_path,  octree, target_class, timer, publish_cast=False, publish_hits=False, publish_path=True, swarm=None):
        super().__init__('crazyflie_object')

        self.swarm = swarm if swarm is not None else Crazyswarm()
        self.timeHelper = self.swarm.timeHelper
        if os.getenv("UAV_CLOCK_FILE"):
            self.timeHelper = SimulationTime(self.swarm.allcfs, os.environ["UAV_CLOCK_FILE"])
        self.drone = self.swarm.allcfs.crazyflies[0]     # Crazyflie object for controll of the aircraft
        self.trajTimer = TrajTimer(self)
        self.pose = PoseStamped().pose
        self.pose_history = deque()
        self.path = Path()
        self.path.header.frame_id = 'map'

        self.publish_cast = publish_cast
        self.publish_hits = publish_hits
        self.publish_path = publish_path

        self.octree = octree
        # Camera's origin & yaw in world coordinates
        self.camera_origin_world = None
        self.camera_roll = None # radians
        self.camera_pitch = None # radians
        self.camera_yaw = None # radians
        self.K, self.dist_coeffs, self.image_w, self.image_h = load_camera_params(yaml_path)

        self.target_class = target_class    # Target class for detection
        self.hit_points_by_class = {}
        # DBSCAN hyperparameters
        self.eps = 0.3
        self.min_samples = 10
        self.target_min_samples = 3

        # Subscribe to the pose and detections topics
        self.pose_sub = self.create_subscription(PoseStamped, '/cf_1/pose', self.pose_callback, 5)
        self.boxes_sub = self.create_subscription(BoundingBoxes, '/yolo/detections', self.detection_callback, 5)
        # Publish path, cast direction and hits
        self.pub_cast = self.create_publisher(PointCloud2, '/camera/detections_direction', 5)
        self.pub_hits = self.create_publisher(PointCloud2, '/camera/ray_hits', 5)
        self.pub_path = self.create_publisher(Path, '/cf_1/path', 5)

        # Flags for searching
        self.object_found = False
        self.target_position = None
        self.record_observations = os.getenv("UAV_RECORD_DATA") == "1"
        self.space_scanning = False
        self.searching_flag = False
        self.started_traj = False
        self.first_pass = True
        self.counter = 0
        self.timer = timer


    def pose_callback(self, msg):
        """Callback function to process received position data"""
        self.pose = msg.pose
        self.camera_origin_world = np.array([msg.pose.position.x, msg.pose.position.y, msg.pose.position.z], dtype=np.float64)
        self.camera_roll, self.camera_pitch, self.camera_yaw = self.get_roll_pitch_yaw(msg.pose)
        if os.getenv("UAV_DETECTOR") == "cloud":
            received_ns = time.time_ns()
            self.pose_history.append((received_ns, self.camera_origin_world,
                                      (self.camera_roll, self.camera_pitch, self.camera_yaw)))
            while self.pose_history[0][0] < received_ns - CLOUD_FRAME_MAX_AGE_NS - 1_000_000_000:
                self.pose_history.popleft()
        if self.publish_path:
            new_pose = PoseStamped()
            new_pose.header = msg.header
            new_pose.pose = msg.pose
            self.path.poses.append(new_pose)

            # Publish the path
            self.path.header.stamp = self.get_clock().now().to_msg()
            self.pub_path.publish(self.path)



    def detection_callback(self, boxes_msg):

        if (self.camera_origin_world is None) or (self.camera_yaw is None) or not self.searching_flag:
            return

        target_box = any(box.class_name == self.target_class for box in boxes_msg.bounding_boxes)
        origin = self.camera_origin_world
        angles = (self.camera_roll, self.camera_pitch, self.camera_yaw)
        if boxes_msg.header.frame_id == "uav_camera_received":
            stamp = boxes_msg.header.stamp
            frame_ns = stamp.sec * 10**9 + stamp.nanosec
            if not self.pose_history:
                if target_box:
                    print("Target box skipped: pose history is empty", flush=True)
                return
            pose_ns, origin, angles = min(self.pose_history, key=lambda item: abs(item[0] - frame_ns))
            if abs(pose_ns - frame_ns) > 250_000_000 or time.time_ns() - frame_ns > CLOUD_FRAME_MAX_AGE_NS:
                if target_box:
                    print(f"Target box skipped: stale frame or pose mismatch ({abs(pose_ns - frame_ns) / 1e6:.0f} ms)", flush=True)
                return
        rotation = camera_to_world_rotation(*angles)

        # We'll collect 3D points from all bounding boxes that match
        direction_points = []
        hit_points = []
        classes_of_hits = []
        self.counter += 1

        observations = []
        target_hit = False
        for box in sorted(boxes_msg.bounding_boxes, key=lambda detection: -detection.probability):
            u_center = int(box.x_center)
            v_center = int(box.y_center)

            # 1) Convert (u, v) -> direction in camera coords
            d_cam = pixel_to_3d_direction(u_center, v_center, self.K, self.dist_coeffs)
            # 2) Convert camera direction -> world direction
            d_world = rotation @ d_cam

            end = np.array([0.0, 0.0, 0.0], dtype=np.float64)
            hit_point = self.octree.octree.castRay(
                origin=origin,
                direction=d_world,
                end=end,
                ignoreUnknownCells=True,
            )
            if self.record_observations:
                observations.append({
                    "label": box.class_name, "score": round(box.probability, 3),
                    "pixel_center": [u_center, v_center],
                    "map_hit_m": end.tolist() if hit_point else None,
                })
            if hit_point:
                hit_points.append(end)
                # Store this in a dictionary keyed by class_name
                class_name = box.class_name
                if class_name not in self.hit_points_by_class:
                    self.hit_points_by_class[class_name] = []
                if class_name != self.target_class or not target_hit:
                    self.hit_points_by_class[class_name].append(end.copy())
                target_hit = target_hit or class_name == self.target_class
                classes_of_hits.append(class_name)

                # Visualize direction of cast to the object
                dist = np.linalg.norm(origin - end)
                t_vals = np.arange(0.0, dist, 0.1)  # Point every 0.1m
                points_xyz = []
                for t in t_vals:
                    pw = origin + t * d_world
                    points_xyz.append(pw)
                points_xyz = np.array(points_xyz, dtype=np.float32)
                direction_points.append(points_xyz)


        if self.record_observations:
            stamp = boxes_msg.header.stamp
            print("Observation:", json.dumps({
                "target": self.target_class,
                "frame": [stamp.sec, stamp.nanosec],
                "clock": "host_received" if boxes_msg.header.frame_id == "uav_camera_received" else "camera",
                "pose_m": origin.tolist(),
                "roll_pitch_yaw_rad": list(angles),
                "detections": observations,
            }), flush=True)
        if target_hit and not self.object_found and not self.space_scanning:
            count = len(self.hit_points_by_class[self.target_class])
            print(f"Target ray hit: {self.target_class}; accepted frame hits={count}", flush=True)
            self.check_for_object(self.target_class)
        elif target_box and not target_hit:
            print(f"Target box for {self.target_class} produced no map hit", flush=True)

        # ---- Publish the points as pointcloud
        if len(direction_points) > 0 and self.publish_cast:
            cat_points = np.concatenate(direction_points, axis=0)
            pc2_msg = xyz_array_to_pointcloud2(self, cat_points, frame_id='map')
            self.pub_cast.publish(pc2_msg)

        # ---- Publish the hits as pointcloud
        if len(hit_points) > 0 and self.publish_hits:
            hits_xyz = np.array(hit_points, dtype=np.float32)
            pc2_hits_msg = xyz_array_to_pointcloud2(self, hits_xyz, frame_id='map')
            self.pub_hits.publish(pc2_hits_msg)


    def stop_trajectory(self):
        self.started_traj = False
        self.drone.goTo(np.array([self.pose.position.x, self.pose.position.y, self.pose.position.z]), self.camera_yaw, 3.0)


    def check_for_object(self, target):
        if self.object_found:
            return True
        all_hits = self.hit_points_by_class.get(target, ())
        if len(all_hits) < self.target_min_samples:
            return False
        hits = np.array(all_hits, dtype=np.float64)
        labels = DBSCAN(eps=self.eps, min_samples=self.target_min_samples).fit_predict(hits)
        valid = labels[labels >= 0]
        if not len(valid):
            return False
        center = hits[labels == valid[0]].mean(axis=0)
        self.target_position = tuple(map(float, center))
        self.object_found = True
        if self.started_traj:
            self.stop_trajectory()
        print(f"{target} confirmed at {center.round(2).tolist()} from consistent frame hits", flush=True)
        return True


    def get_position(self):
        """Returns the latest known position of the drone"""
        return (self.pose.position.x, self.pose.position.y, self.pose.position.z)


    def get_roll_pitch_yaw(self, pose):
        q = [pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w]
        roll, pitch, yaw = euler_from_quaternion(q)
        return (roll, pitch, yaw)

    def cluster_and_average(self):
        """
        For each class, run DBSCAN on all its 3D hits.
        Then compute the average of each cluster.
        Return a dict: class_name -> list of cluster centroids.
        """

        class_centers = {}  # class_name -> [ [cx,cy,cz], [cx2,cy2,cz2], ... ]

        for class_name, hits in self.hit_points_by_class.items():
            points_arr = np.array(hits, dtype=np.float64)
            if points_arr.shape[0] < self.min_samples:
                # Not enough points to form a cluster
                continue

            db = DBSCAN(eps=self.eps, min_samples=self.min_samples)
            labels = db.fit_predict(points_arr)

            unique_labels = set(labels)
            centers = []
            for lbl in unique_labels:
                if lbl == -1:   # outlier in DBSCAN
                    continue
                # Average all points in this cluster
                cluster_points = points_arr[labels == lbl]
                centroid = cluster_points.mean(axis=0)
                centers.append(centroid)
            if len(centers) > 0:
                class_centers[class_name] = centers

        return class_centers


    def total_distance(self, path_msg):
        length = 0.0
        poses = path_msg.poses
        # Need at least 2 poses to have a segment
        if len(poses) < 2:
            return length

        # Iterate over pose pairs
        for prev_ps, curr_ps in zip(poses, poses[1:]):
            x1 = prev_ps.pose.position.x
            y1 = prev_ps.pose.position.y
            z1 = prev_ps.pose.position.z

            x2 = curr_ps.pose.position.x
            y2 = curr_ps.pose.position.y
            z2 = curr_ps.pose.position.z

            dx = x2 - x1
            dy = y2 - y1
            dz = z2 - z1

            length += math.sqrt(dx*dx + dy*dy + dz*dz)
        return length

if __name__ == '__main__':
    main()
