#!/usr/bin/env python3
import os
import time
from urllib.error import URLError

import cv2

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from crazytask.perception.perception_backend import CLOUD_FRAME_MAX_AGE_NS, CloudYolo, LocalYolo
from yolo_ros_msgs.msg import BoundingBox, BoundingBoxes
from cv_bridge import CvBridge
from crazytask.perception.medkit_marker import medkit_detections


class ImageStreamerNode(Node):
    def __init__(self):
        super().__init__("image_node")

        self.cloud = os.getenv("UAV_DETECTOR", "local") == "cloud"
        self.medkit_scene = os.getenv("UAV_SCENE") == "red_medkit"
        self.detector = CloudYolo() if self.cloud else LocalYolo()
        self.get_logger().info("Using cloud YOLO11 Large" if self.cloud else "Using local YOLO")

        # Keep the newest frame when CPU inference trails the camera.
        self.image_sub = self.create_subscription(Image, '/cf_1/image', self.callback, 1)
        self.detection_publisher = self.create_publisher(BoundingBoxes, "/yolo/detections", 50)
        self.cv_bridge = CvBridge()



    def callback(self, img_msg):
        received_ns = time.time_ns()
        cv_image = self.cv_bridge.imgmsg_to_cv2(img_msg, desired_encoding='bgr8')
        detections = []
        markers = list(medkit_detections(cv_image)) if self.medkit_scene else []
        try:
            results = list(self.detector.detect(cv_image))
        except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError) as error:
            if not self.cloud:
                raise
            # Failed requests are missing observations, not negative detections.
            self.get_logger().warning(f"Cloud detection failed: {error}", throttle_duration_sec=5.0)
            if not markers:
                return
            results = []
        if self.cloud and time.time_ns() - received_ns > CLOUD_FRAME_MAX_AGE_NS:
            return
        for detection in [*results, *markers]:
            x1, y1, x2, y2 = detection.xyxy
            detections.append([(x1 + x2) // 2, (y1 + y2) // 2,
                               detection.confidence, detection.label, detection.class_id])
            cv2.rectangle(cv_image, (x1, y1), (x2, y2), (0, 255, 0), 1)
            cv2.putText(cv_image, detection.label, (x1, y1 - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.40, (0, 255, 0), 1)

        cv2.imshow("YOLO Detections", cv_image)
        cv2.waitKey(1)
        if rclpy.ok():
            message = self.create_detection_msg(detections, img_msg)
            if self.cloud:
                # Gazebo image stamps and Crazyflie pose stamps use different clocks.
                # Use host reception time on both sides to pair them in this simulator.
                message.header.frame_id = "uav_camera_received"
                message.header.stamp.sec, message.header.stamp.nanosec = divmod(received_ns, 10**9)
            self.detection_publisher.publish(message)

    def create_detection_msg(self, detections, img_msg):
        detection_boxes_msg = BoundingBoxes()
        detection_boxes_msg.header = img_msg.header
        if detections:
            for i, detection in enumerate(detections):
                # Bounding box
                bbox = BoundingBox()
                bbox.probability = detection[2]
                bbox.x_center = detection[0]
                bbox.y_center= detection[1]
                bbox.id = detection[4]
                bbox.class_name = detection[3]
                detection_boxes_msg.bounding_boxes.append(bbox)
        return detection_boxes_msg


def main(args=None):
    import signal
    from rclpy.signals import SignalHandlerOptions
    # Let an active callback finish before invalidating the ROS publisher.
    stopping = False

    def request_stop(*_):
        nonlocal stopping
        stopping = True

    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    node = ImageStreamerNode()
    try:
        while rclpy.ok() and not stopping:
            rclpy.spin_once(node, timeout_sec=0.2)
    finally:
        node.destroy_node()
        cv2.destroyAllWindows()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
