"""Interactive supervised language commands for a mock or CrazySim drone."""

from __future__ import annotations

import argparse
import math
import os
import sys
from dataclasses import replace

from crazytask.cli import _load_project_env
from crazytask.providers.operator_llm import HTTPCommandProvider, SmolCommandProvider
from crazytask.core.models import ActionName, ProposedAction
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.crazysim_adapter import CrazySimAdapter
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.tools.crazyflie_tools import CrazyflieTools


class OperatorConsole:
    """Keep the LLM proposal and verified simulator outcome visibly separate."""

    def __init__(self, provider: HTTPCommandProvider, tools: CrazyflieTools,
                 target_name: str = "MedKit") -> None:
        self.provider, self.tools, self.target_name = provider, tools, target_name
        self.gate = SafetyGate()
        self.history: list[dict] = []

    def handle(self, utterance: str) -> str:
        observation = self.tools.observe(self.target_name, include_image=False)
        if utterance.strip().lower() in {"status", "where are you?"}:
            return f"Position {observation.position} m; airborne={observation.airborne}."
        decision = self.provider.interpret(utterance, observation, self.history)
        observation = self.tools.observe(self.target_name, include_image=False)
        if decision.circle_radius is not None:
            outcome = self.fly_circle(decision.circle_radius, observation)
        elif decision.action is None:
            outcome = "No flight action proposed."
        else:
            allowed, reason = self.gate.validate(decision.action, observation)
            if allowed:
                ok, message = self.tools.execute(decision.action, self.target_name)
                outcome = f"Executed: {message}" if ok else f"Execution failed: {message}"
            else:
                outcome = f"Rejected by local safety gate: {reason}"
        self.history.append({"operator": utterance, "reply": decision.reply,
                             "action": decision.action.to_dict() if decision.action else None,
                             "outcome": outcome})
        return f"LLM: {decision.reply}\nController: {outcome}"

    def fly_circle(self, radius, state):
        # Start on the perimeter. A center one radius to the left makes the
        # first motion forward and the last waypoint the starting position.
        if not state.airborne:
            return "Take off before requesting a circle."
        x, y, z = state.position
        route = []
        predicted = state
        for step in range(1, 17):
            angle = math.tau * step / 16
            point = (x + radius * (math.cos(angle) - 1), y + radius * math.sin(angle), z)
            action = ProposedAction(ActionName.MOVE_TO_WAYPOINT, dict(zip("xyz", point)))
            allowed, reason = self.gate.validate(action, predicted)
            if not allowed:
                return f"Circle rejected before movement: {reason}"
            route.append(action)
            predicted = replace(predicted, position=point)
        for step, action in enumerate(route, 1):
            state = self.tools.observe(self.target_name, include_image=False)
            allowed, reason = self.gate.validate(action, state)
            if not allowed:
                return f"Circle stopped before waypoint {step}: {reason}"
            ok, message = self.tools.execute(action, self.target_name)
            if not ok:
                return f"Circle stopped at waypoint {step}: {message}"
        return "Completed all 16 circle waypoints."

    def recover(self) -> None:
        """Return and land on console exit without asking the LLM."""
        state = self.tools.observe(self.target_name, include_image=False)
        if state.airborne:
            self.tools.execute(ProposedAction(ActionName.RETURN_HOME), self.target_name)
            state = self.tools.observe(self.target_name, include_image=False)
        if state.airborne:
            self.tools.execute(ProposedAction(ActionName.LAND), self.target_name)


def main() -> None:
    _load_project_env()
    parser = argparse.ArgumentParser(description="Talk to the local LLM to control a simulated drone")
    parser.add_argument("--simulator", choices=("mock", "crazysim"), default="mock")
    parser.add_argument("--target", default="MedKit")
    parser.add_argument("--provider", choices=("smolvlm", "configured"), default="configured")
    parser.add_argument("--t350-stable", action="store_true",
                        help="Use the tuned T350 controller for live CrazySim commands")
    args = parser.parse_args()
    if args.provider == "smolvlm":
        from crazytask.smolvlm_trial import SmolVLMTrial
        interpreter = sys.executable if os.name == "nt" else "/mnt/c/Python313/python.exe"
        provider = SmolCommandProvider(SmolVLMTrial(interpreter))
    else:
        provider = HTTPCommandProvider.from_environment()
    try:
        backend = (MockCrazyflieSimulator() if args.simulator == "mock"
                   else CrazySimAdapter(t350_stable=args.t350_stable,
                                        startup_status=lambda message: print(message, flush=True)))
    except KeyboardInterrupt:
        print("Console startup cancelled before flight commands.")
        return
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f"Could not start the flight console: {exc}\n")
    console = OperatorConsole(provider, CrazyflieTools(backend), args.target)
    print(f"Connected to {args.simulator}. World directions: right +x, forward +y. "
          "Type status, or exit to quit.")
    try:
        while True:
            try:
                utterance = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if utterance.lower() in {"exit", "quit"}:
                break
            if not utterance:
                continue
            try:
                print(console.handle(utterance))
            except Exception as exc:
                print(f"Command failed: {exc}")
    finally:
        try:
            console.recover()
        except Exception as exc:
            print(f"Recovery failed: {exc}")
        close = getattr(backend, "close", None)
        if close:
            close()


if __name__ == "__main__":
    main()
