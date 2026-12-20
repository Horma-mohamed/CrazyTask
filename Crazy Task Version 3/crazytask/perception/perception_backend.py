"""Frame detectors for the UAV project. Results use original image pixels."""

import base64
import json
import os
import uuid

CLOUD_REQUEST_TIMEOUT_S = 12
CLOUD_FRAME_MAX_AGE_NS = 15_000_000_000
from dataclasses import dataclass
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Detection:
    xyxy: tuple[int, int, int, int]
    label: str
    class_id: int
    confidence: float | None


class LocalYolo:
    def __init__(self):
        import torch
        from ultralytics import YOLO

        torch.set_num_threads(1)
        self.model = YOLO(os.getenv("UAV_WEIGHTS", "yolo11n.pt"))
        self.model.to("cpu")
        self.image_size = int(os.getenv("UAV_IMAGE_SIZE", "640"))

    def detect(self, frame):
        aliases = {60: "table", 62: "monitor"}
        for result in self.model.predict(source=frame, conf=0.5, device="cpu",
                                         verbose=False, imgsz=self.image_size):
            for box in result.boxes:
                class_id = int(box.cls[0].item())
                yield Detection(tuple(map(int, box.xyxy[0])),
                                aliases.get(class_id, result.names[class_id]),
                                class_id, box.conf[0].item())


class CloudYolo:
    """Ultralytics dedicated endpoint accepting multipart camera frames."""

    def __init__(self):
        self.url = os.environ["UAV_YOLO_ENDPOINT"].rstrip("/") + "/predict"
        if not self.url.startswith("https://"):
            raise ValueError("The cloud detector requires an HTTPS endpoint")
        self.api_key = os.environ["ULTRALYTICS_API_KEY"]
        self.image_size = int(os.getenv("UAV_IMAGE_SIZE", "640"))

    def detect(self, frame):
        import cv2

        ok, encoded = cv2.imencode(".png", frame)
        if not ok:
            raise ValueError("Could not encode camera frame")
        fields = {"imgsz": str(self.image_size), "conf": "0.5", "normalize": "false"}
        boundary = uuid.uuid4().hex
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key, value in fields.items()
        ]
        parts.extend([
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="frame.png"\r\n'
            'Content-Type: image/png\r\n\r\n'.encode(),
            encoded.tobytes(),
            f'\r\n--{boundary}--\r\n'.encode(),
        ])
        request = Request(self.url, data=b"".join(parts), headers={
            "Authorization": "Bearer " + self.api_key,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        })
        with urlopen(request, timeout=CLOUD_REQUEST_TIMEOUT_S) as response:
            result = json.load(response)["images"][0]
        height, width = frame.shape[:2]
        if result["shape"] != [height, width]:
            raise ValueError("Cloud output dimensions do not match the submitted frame")
        aliases = {60: "table", 62: "monitor"}
        for item in result["results"]:
            box = item["box"]
            x1, y1, x2, y2 = (int(box[key]) for key in ("x1", "y1", "x2", "y2"))
            if 0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height:
                class_id = int(item["class"])
                yield Detection((x1, y1, x2, y2), aliases.get(class_id, item["name"]),
                                class_id, float(item["confidence"]))


class UltralyticsVlm:
    """Explicit still-image client for evaluating the cloud detector."""

    def __init__(self, classes, model="vlm-4b"):
        if model not in {"vlm-2b", "vlm-4b"}:
            raise ValueError("Choose vlm-2b or vlm-4b")
        self.classes = tuple(classes)
        if not 1 <= len(self.classes) <= 200 or not all(
            isinstance(name, str) and name.strip() for name in self.classes
        ):
            raise ValueError("Provide between 1 and 200 nonempty class names")
        self.model = model

    def detect(self, frame):
        import cv2

        ok, image = cv2.imencode(".png", frame)
        if not ok:
            raise ValueError("Could not encode camera frame")
        source = base64.b64encode(image.tobytes()).decode("ascii")
        fields = {"source": source, "model": self.model,
                  "classes": json.dumps(self.classes), "normalize": "false"}
        boundary = "UAVDetectionMultipart"
        # Field content cannot include a multipart boundary at a line start.
        body = "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            for name, value in fields.items()
        ) + f"--{boundary}--\r\n"
        payload = body.encode()
        if len(payload) >= 4_500_000:
            raise ValueError("Encoded image exceeds Ultralytics request limit")
        request = Request(
            "https://api.ultralytics.com/v1/predict", data=payload,
            headers={"Authorization": "Bearer " + os.environ["ULTRALYTICS_API_KEY"],
                     "Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urlopen(request, timeout=10) as response:
            results = json.load(response)["images"][0]["results"]
        height, width = frame.shape[:2]
        for item in results:
            box = item["box"]
            x1, y1, x2, y2 = (int(box[key]) for key in ("x1", "y1", "x2", "y2"))
            if 0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height:
                yield Detection((x1, y1, x2, y2), item["name"], int(item["class"]), None)
