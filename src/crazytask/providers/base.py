"""Common action-proposal interface for planner providers."""

from __future__ import annotations

from typing import Protocol

from crazytask.core.models import Mission, PerceptionSnapshot, ProposedAction


class PlannerProvider(Protocol):
    def propose_action(self, mission: Mission, perception: PerceptionSnapshot, history: list[dict]) -> ProposedAction:
        """Return one discrete, high-level action proposal."""


