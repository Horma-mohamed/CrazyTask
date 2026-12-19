"""Mission-level planner backed by one cloud LLM proposal per loop iteration."""

from __future__ import annotations

from crazytask.core.models import Mission, PerceptionSnapshot, ProposedAction
from crazytask.providers.base import PlannerProvider


class PlannerAgent:
    """Reason over mission and PerceptionAgent report; propose the next action."""

    def __init__(self, provider: PlannerProvider) -> None:
        self.provider = provider

    def plan_next_action(
        self, mission: Mission, perception: PerceptionSnapshot, history: list[dict]
    ) -> ProposedAction:
        return self.provider.propose_action(mission, perception, history)
