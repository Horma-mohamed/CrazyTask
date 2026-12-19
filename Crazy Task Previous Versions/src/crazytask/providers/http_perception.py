"""Generic JSON-over-HTTP scene reasoning provider for a local or cloud vision model."""

from __future__ import annotations

import json
import os
from crazytask.providers.transport import request_json

from crazytask.core.models import Observation, PerceptionSnapshot


class GenericHTTPPerceptionProvider:
    """Vision adapter. Translate payloads if the selected API differs."""

    def __init__(self, endpoint: str, api_key: str, model: str, request_timeout: float = 45.0, api_format: str = "generic") -> None:
        if not endpoint:
            raise ValueError("CRAZYTASK_PERCEPTION_URL is required for HTTP perception")
        if not model:
            raise ValueError("CRAZYTASK_PERCEPTION_MODEL is required for HTTP perception")
        self.endpoint, self.api_key, self.model = endpoint, api_key, model
        self.request_timeout = request_timeout
        self.api_format = api_format

    @classmethod
    def from_environment(cls) -> "GenericHTTPPerceptionProvider":
        return cls(
            os.environ.get("CRAZYTASK_PERCEPTION_URL", ""),
            os.environ.get("CRAZYTASK_PERCEPTION_API_KEY", ""),
            os.environ.get("CRAZYTASK_PERCEPTION_MODEL", ""),
            api_format=os.getenv("CRAZYTASK_PERCEPTION_API_FORMAT", "generic"),
        )

    def analyze(self, observation: Observation) -> PerceptionSnapshot:
        body = {
            "model": self.model,
            "instructions": (
                "You are CrazyTask's Perception Agent. Reason from the supplied camera image and telemetry only. "
                "Identify the requested target and relevant landmarks or obstacles, estimate target position only "
                "when supported by visual evidence and the supplied coordinate frame, and report uncertainty. "
                "Do not choose flight actions. Return only the requested structured scene report."
            ),
            "target_name": observation.target_name,
            "image_data_uri": observation.image_data_uri,
            "telemetry": {
                "position": observation.position,
                "home_position": observation.home_position,
                "airborne": observation.airborne,
                "last_action_ok": observation.last_action_ok,
                "last_action_message": observation.last_action_message,
            },
            "response_format": {
                "scene_summary": "string",
                "visible_landmarks": "array of strings",
                "target_visible": "boolean",
                "target_confirmed": "boolean",
                "estimated_target_position": "three-number array or null",
                "confidence": "number from 0 to 1",
            },
        }
        result = request_json(self.endpoint, self.api_key, body, self.request_timeout, self.api_format)

        try:
            estimate = result.get("estimated_target_position")
            visible_landmarks = result.get("visible_landmarks", [])
            confidence = result["confidence"]
            # Validate the remote scene report before handing it to the planner and safety gate.
            if not isinstance(result.get("scene_summary"), str):
                raise TypeError("scene_summary must be text")
            if not isinstance(visible_landmarks, list) or not all(isinstance(item, str) for item in visible_landmarks):
                raise TypeError("visible_landmarks must be a list of strings")
            if not isinstance(result.get("target_visible"), bool) or not isinstance(result.get("target_confirmed"), bool):
                raise TypeError("target_visible and target_confirmed must be booleans")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= confidence <= 1.0:
                raise TypeError("confidence must be a number between zero and one")
            if estimate is not None and (
                not isinstance(estimate, list)
                or len(estimate) != 3
                or any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in estimate)
            ):
                raise TypeError("estimated_target_position must be a three-number list or null")
            return PerceptionSnapshot(
                observation=observation,
                scene_summary=result["scene_summary"],
                visible_landmarks=tuple(visible_landmarks),
                target_visible=result["target_visible"],
                target_confirmed=result["target_confirmed"],
                estimated_target_position=tuple(float(v) for v in estimate) if estimate is not None else None,
                confidence=float(confidence),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("Perception response does not match the required structured schema") from exc
