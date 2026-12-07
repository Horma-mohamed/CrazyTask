"""Interface for the scene-reasoning agent's perception backend."""

from __future__ import annotations

from typing import Protocol

from crazytask.core.models import Observation, PerceptionSnapshot


class PerceptionProvider(Protocol):
    def analyze(self, observation: Observation) -> PerceptionSnapshot:
        """Reason over image and permitted telemetry, returning a structured scene report."""
