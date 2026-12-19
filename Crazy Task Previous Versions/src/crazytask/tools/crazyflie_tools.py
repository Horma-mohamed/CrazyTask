"""Allowlisted high-level Crazyflie tools exposed to the planner."""

from __future__ import annotations

from crazytask.core.models import Observation, ProposedAction
from crazytask.simulators.base import Simulator


class CrazyflieTools:
    """Tool facade; the planner sees only the allowlisted Crazyflie actions."""

    def __init__(self, backend: Simulator) -> None:
        self.backend = backend

    def observe(self, target_name: str, *, include_image: bool = True) -> Observation:
        return self.backend.observe(target_name, include_image=include_image)

    def execute(self, action: ProposedAction, target_name: str) -> tuple[bool, str]:
        return self.backend.execute(action, target_name)

    def set_target_confirmed(self, confirmed: bool) -> None:
        """Share the latest visual confirmation with safety checks when supported."""
        setter = getattr(self.backend, "set_target_confirmed", None)
        if setter is not None:
            setter(confirmed)
