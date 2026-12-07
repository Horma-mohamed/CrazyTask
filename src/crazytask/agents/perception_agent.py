"""Reason over current sensor input and return a structured scene interpretation."""

from __future__ import annotations

from crazytask.core.models import Observation, PerceptionSnapshot
from crazytask.providers.perception_base import PerceptionProvider


class PerceptionAgent:
    """A reasoning agent that converts image/state into scene facts and confidence."""

    def __init__(self, provider: PerceptionProvider) -> None:
        self.provider = provider

    def reason_about_scene(self, observation: Observation) -> PerceptionSnapshot:
        return self.provider.analyze(observation)
