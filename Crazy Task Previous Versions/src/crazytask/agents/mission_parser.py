"""Validate operator language and create a normalized run mission."""

from __future__ import annotations

from crazytask.core.models import Mission


class MissionParseError(ValueError):
    pass


class MissionParser:
    """Lightweight parser boundary; target resolution is configured, not guessed.

    The first version deliberately accepts free-form task wording but requires the
    operator or scenario config to provide target/home names explicitly. A richer
    parser can be added without changing the run harness contract.
    """

    def parse(
        self,
        text: str,
        *,
        target_name: str = "MedKit",
        home_name: str = "Home",
        max_steps: int = 20,
        timeout_seconds: float = 120.0,
    ) -> Mission:
        clean_text = text.strip()
        # Check the mission text and explicit labels. The caller provides the target and home names.
        if not clean_text:
            raise MissionParseError("Mission text cannot be empty.")
        if not target_name.strip() or not home_name.strip():
            raise MissionParseError("Target and home names must be non-empty.")
        if max_steps < 1:
            raise MissionParseError("max_steps must be at least 1.")
        if timeout_seconds <= 0:
            raise MissionParseError("timeout_seconds must be greater than zero.")
        return Mission(clean_text, target_name.strip(), home_name.strip(), max_steps, timeout_seconds)
