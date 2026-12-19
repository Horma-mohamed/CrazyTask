"""Simulator backend contract used by Crazyflie tools."""

from __future__ import annotations

from typing import Protocol

from crazytask.core.models import Observation, ProposedAction


class Simulator(Protocol):
    def observe(self, target_name: str, *, include_image: bool = True) -> Observation: ...

    def execute(self, action: ProposedAction, target_name: str) -> tuple[bool, str]: ...
