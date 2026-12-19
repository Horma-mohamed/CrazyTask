"""Orchestrate one perception-plan-check-act-observe run."""

from __future__ import annotations

import time
import uuid
from dataclasses import replace

from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import ActionName, Mission, ProposedAction, RunEvent, RunResult
from crazytask.safety.guardrails import SafetyGate
from crazytask.tools.crazyflie_tools import CrazyflieTools


class AgentRun:
    def __init__(
        self,
        planner: PlannerAgent,
        perception: PerceptionAgent,
        tools: CrazyflieTools,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        self.planner = planner
        self.perception = perception
        self.tools = tools
        self.safety_gate = safety_gate or SafetyGate()

    def execute(self, mission: Mission) -> RunResult:
        """Keep a result and recovery record even when a sensor or tool raises."""
        events = []
        run_id = str(uuid.uuid4())
        started = time.monotonic()
        try:
            result = self._execute(mission, events, run_id)
        except (Exception, KeyboardInterrupt) as exc:
            step = events[-1].step if events else 0
            events.append(RunEvent(step, "runtime_error", str(exc)))
            result = RunResult(run_id, mission.text, "runtime_error", step, str(exc), events)
        if result.status != "success":
            # Recovery uses only telemetry and simulator tools. A camera or model
            # failure still triggers return-home before the landing attempt.
            try:
                state = self.tools.observe(mission.target_name, include_image=False)
                if state.airborne:
                    ok, message = self.tools.execute(ProposedAction(ActionName.RETURN_HOME), mission.target_name)
                    result.events.append(RunEvent(result.steps, "safe_recovery", message, {"ok": ok}))
                    state = self.tools.observe(mission.target_name, include_image=False)
                if state.airborne:
                    ok, message = self.tools.execute(ProposedAction(ActionName.LAND), mission.target_name)
                    result.events.append(RunEvent(result.steps, "safe_land", message, {"ok": ok}))
            except Exception as exc:
                result.events.append(RunEvent(result.steps, "recovery_error", str(exc)))
        result.events.append(RunEvent(result.steps, "run_metrics", "Wall-clock execution duration",
                                      {"duration_seconds": time.monotonic() - started}))
        return result

    def _execute(self, mission: Mission, events: list[RunEvent], run_id: str) -> RunResult:
        """Observe, interpret, choose one tool, validate it, execute, and repeat."""
        started = time.monotonic()
        # The planner sees previous proposals and outcomes. Run events also retain diagnostics for review.
        history: list[dict] = []
        status = "failed"
        summary = "Run ended without a terminal result."
        step = 0

        events.append(RunEvent(0, "run_started", f"Mission accepted: {mission.text}"))
        for step in range(1, mission.max_steps + 1):
            if time.monotonic() - started >= mission.timeout_seconds:
                status = "timeout"
                summary = "Run time limit reached."
                events.append(RunEvent(step, "limit", summary))
                break

            # Agent 1 reasons over the latest image and telemetry.
            try:
                observation = self.tools.observe(mission.target_name,
                                                 include_image=self.perception.needs_image())
                scene = self.perception.reason_about_scene(observation)
            except Exception as exc:
                status = "perception_error"
                summary = f"Perception agent failed: {exc}"
                events.append(RunEvent(step, "perception_error", summary))
                break
            # Feed the perception decision back into the observation used by the safety gate.
            # Retain a confirmed sighting while the camera faces away on the return leg.
            confirmed = observation.target_confirmed or scene.target_confirmed
            self.tools.set_target_confirmed(confirmed)
            observation = replace(observation, target_confirmed=confirmed)
            scene = replace(scene, observation=observation, target_confirmed=confirmed)

            if time.monotonic() - started >= mission.timeout_seconds:
                status = "timeout"
                summary = "Run time limit reached while waiting for the Perception Agent."
                events.append(RunEvent(step, "limit", summary))
                break

            events.append(
                RunEvent(
                    step,
                    "perception_result",
                    scene.scene_summary,
                    {
                        "visible_landmarks": list(scene.visible_landmarks),
                        "target_visible": scene.target_visible,
                        "target_confirmed": scene.target_confirmed,
                        "estimated_target_position": scene.estimated_target_position,
                        "confidence": scene.confidence,
                        "target_bearing_rad": scene.target_bearing_rad,
                        "front_range_m": scene.front_range_m,
                        "heading_rad": scene.heading_rad,
                    },
                )
            )
            # Agent 2 reasons over the mission and Agent 1's structured report.
            try:
                action = self.planner.plan_next_action(mission, scene, history)
            except Exception as exc:
                status = "provider_error"
                summary = f"Planner agent failed: {exc}"
                events.append(RunEvent(step, "provider_error", summary))
                break

            if time.monotonic() - started >= mission.timeout_seconds:
                status = "timeout"
                summary = "Run time limit reached while waiting for the planner provider."
                events.append(RunEvent(step, "limit", summary))
                break

            approved, reason = self.safety_gate.validate(action, observation)
            events.append(RunEvent(step, "action_proposed", action.note or action.name.value, action.to_dict()))
            # Let the planner revise its proposal on the next step using the rejection reason.
            if not approved:
                events.append(RunEvent(step, "action_rejected", reason, action.to_dict()))
                history.append({"action": action.to_dict(), "result": {"ok": False, "message": reason}})
                continue

            if action.name == ActionName.COMPLETE:
                status = "success"
                summary = "Target confirmed and mission marked complete."
                events.append(RunEvent(step, "run_completed", summary))
                break

            ok, message = self.tools.execute(action, mission.target_name)
            history.append({"action": action.to_dict(), "result": {"ok": ok, "message": message}})
            events.append(RunEvent(step, "action_executed" if ok else "action_failed", message, action.to_dict()))

            # Read telemetry after the tool runs. The next planning step fetches a fresh camera frame.
            updated = self.tools.observe(mission.target_name, include_image=False)
            if action.name == ActionName.LAND and ok:
                at_home = sum((a - b) ** 2 for a, b in zip(updated.position[:2], updated.home_position[:2])) ** 0.5 <= self.safety_gate.limits.home_tolerance
                landed = not updated.airborne
                status = "success" if updated.target_confirmed and at_home and landed else "incomplete"
                summary = "Mission completed and landed at home." if status == "success" else "Landing did not satisfy every mission condition."
                events.append(RunEvent(step, "run_completed", summary))
                break
        else:
            status = "step_limit"
            summary = "Maximum action count reached."
            events.append(RunEvent(mission.max_steps, "limit", summary))

        events.append(RunEvent(step, "run_finished", f"status={status}; steps={step}"))
        return RunResult(run_id, mission.text, status, step, summary, events)
