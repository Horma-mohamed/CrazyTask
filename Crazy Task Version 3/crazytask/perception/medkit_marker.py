"""Detect the red-and-white marker on the simulated medkit from camera pixels."""
import cv2
import numpy as np

from crazytask.perception.perception_backend import Detection


def medkit_detections(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 100, 75), (13, 255, 255))
    red |= cv2.inRange(hsv, (167, 100, 75), (179, 255, 255))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        rect = cv2.minAreaRect(contour)
        width, height = rect[1]
        if min(width, height) < 12 or max(width, height) > 3 * min(width, height):
            continue
        if cv2.contourArea(contour) < 0.55 * width * height:
            continue
        corners = cv2.boxPoints(rect)
        square = np.float32([[0, 0], [0, 63], [63, 63], [63, 0]])
        # boxPoints has consistent winding. The cross is invariant to a quarter turn.
        warp = cv2.getPerspectiveTransform(corners, square)
        candidate = cv2.warpPerspective(hsv, warp, (64, 64))
        white = cv2.inRange(candidate, (0, 0, 145), (179, 100, 255))
        parts, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not parts:
            continue
        cross = max(parts, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(cross)
        if not (12 <= w <= 55 and 12 <= h <= 55 and
                abs(x + w / 2 - 32) <= 10 and abs(y + h / 2 - 32) <= 10):
            continue
        component = np.zeros_like(white)
        cv2.drawContours(component, [cross], -1, 255, cv2.FILLED)
        grid = cv2.resize(component[y:y+h, x:x+w], (3, 3), interpolation=cv2.INTER_AREA) / 255
        # The center and all arms must be present, with little white at the corners.
        arms = grid[(0, 1, 1, 1, 2), (1, 0, 1, 2, 1)]
        gaps = grid[(0, 0, 2, 2), (0, 2, 0, 2)]
        if min(arms) < 0.48 or max(gaps) > 0.42:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        yield Detection((x, y, x + w, y + h), "medkit", 100,
                        float((arms.mean() + 1 - gaps.mean()) / 2))
