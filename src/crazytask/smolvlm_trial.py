"""Run a bounded, few-shot SmolVLM mission in the MedKit SITL scene."""

import argparse
import json
import inspect
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen

from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import ActionName, Mission, PerceptionSnapshot, ProposedAction
from crazytask.harness.agent_run import AgentRun
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.crazysim_adapter import CrazySimAdapter
from crazytask.tools.crazyflie_tools import CrazyflieTools


def ollama_request():
    """Read one request from stdin and send it to Windows Ollama."""
    request = Request("http://127.0.0.1:11434/api/chat", sys.stdin.buffer.read(),
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=100) as response:
        sys.stdout.buffer.write(response.read())


class SmolVLMTrial:
    model = "ahmadwaqar/smolvlm2-500m-video:q8"

    def __init__(self, windows_python):
        self.windows_python = windows_python
        self.calls = []

    def ask(self, role, prompt, image=None, schema="json"):
        message = {"role": "user", "content": prompt}
        if image:
            message["images"] = [image.split(",", 1)[1]]
        request = {"model": self.model, "messages": [message], "stream": False,
                   "format": schema, "keep_alive": "3m",
                   "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 70}}
        proc = subprocess.run(
            [self.windows_python, "-c", "import sys\nfrom urllib.request import Request, urlopen\n"
             + inspect.getsource(ollama_request) + "\nollama_request()"],
            input=json.dumps(request).encode(), capture_output=True, timeout=110)
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode(errors="replace").strip())
        response = json.loads(proc.stdout)
        content = response["message"]["content"]
        self.calls.append({"role": role, "response": content,
                           "seconds": response.get("total_duration", 0) / 1e9})
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("Model output must be a JSON object")
        return result

    def analyze(self, observation):
        visible = False
        summary = "Camera classification skipped for this mission stage."
        if (observation.airborne and not observation.target_confirmed
                and not observation.last_action_message.startswith("CrazySim takeoff")):
            result = self.ask(
                "perception",
                'Find a bright white plus on a dark rectangular first-aid panel. '
                'Examples: plain wall -> {"visible":false}; dark panel with white '
                'plus -> {"visible":true}; unclear bright blob -> {"visible":false}. '
                'Inspect this image. Return only JSON with boolean key "visible".'
                ,
                observation.image_data_uri)
            visible = result.get("visible")
            if not isinstance(visible, bool):
                raise ValueError("Perception must return a boolean visible field")
            summary = "First-aid marker visible." if visible else "No clear first-aid marker."
        inspected = observation.last_action_ok and "Inspection is visual" in observation.last_action_message
        return PerceptionSnapshot(observation, summary, target_visible=visible,
                                  target_confirmed=bool(inspected and visible))

    def propose_action(self, mission, perception, history):
        state = perception.observation
        if state.last_action_ok is False:
            raise RuntimeError(f"Flight state interrupted the mission: {state.last_action_message}")
        if history and not state.airborne:
            raise RuntimeError(f"Drone stopped reporting airborne during the mission. Pose: {state.position}")
        if not state.airborne:
            expected = "takeoff"
        elif perception.target_confirmed:
            expected = "land" if abs(state.position[0]) < 0.10 and abs(state.position[1]) < 0.10 else "return_home"
        elif not any(h["action"]["name"] == "move_to_waypoint" for h in history):
            expected = "approach"
        elif perception.target_visible and not any(h["action"]["name"] == "inspect_location" for h in history):
            expected = "inspect"
        else:
            expected = "return_home" if abs(state.position[0]) >= 0.10 or abs(state.position[1]) >= 0.10 else "land"
        schema = {"type": "object", "properties": {
            "action": {"type": "string", "enum": [expected, "wait"]}},
            "required": ["action"], "additionalProperties": False}
        result = self.ask(
            "planning",
            'Select the requested step if the status is READY. Select wait if BLOCKED. '
            'Examples: READY + takeoff -> {"action":"takeoff"}; '
            'BLOCKED + approach -> {"action":"wait"}; '
            'READY + land -> {"action":"land"}. '
            f'Goal: {mission.text} Scene: {perception.scene_summary} '
            f'Status: READY. Requested step: {expected}. '
            f'READY + {expected} ->',
            schema=schema)
        choice = result.get("action")
        if choice == "wait":
            raise RuntimeError("SmolVLM chose to stop this trial")
        if choice != expected:
            raise ValueError(f"Invalid model action {choice!r} for options {expected}, wait")
        mapping = {
            "takeoff": (ActionName.TAKEOFF, {"height": 0.5}),
            "approach": (ActionName.MOVE_TO_WAYPOINT, {"x": 0.35, "y": 0.0, "z": 0.5}),
            "inspect": (ActionName.INSPECT_LOCATION, {"target": mission.target_name}),
            "return_home": (ActionName.RETURN_HOME, {}),
            "land": (ActionName.LAND, {}),
        }
        name, arguments = mapping[choice]
        return ProposedAction(name, arguments)


class TrialBypass(SafetyGate):
    """Bypass the action gate for this fixed-action simulator experiment."""

    def validate(self, action, observation):
        return True, "fixed SITL actions"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-python", default="/mnt/c/Python313/python.exe")
    parser.add_argument("--output", type=Path, default=Path("results/smolvlm-mission.json"))
    parser.add_argument("--bypass-guardrails", action="store_true")
    parser.add_argument("--t350-stable", action="store_true",
                        help="Use the experimentally tuned T350 controller")
    parser.add_argument("--record-trace", action="store_true",
                        help="Save pose, attitude, and motor telemetry for flight analysis")
    args = parser.parse_args()
    trial = SmolVLMTrial(args.windows_python)
    backend = CrazySimAdapter(camera_url="http://127.0.0.1:8090/frame.jpg", move_speed=0.1,
                              t350_stable=args.t350_stable, record_trace=args.record_trace)
    try:
        gate = TrialBypass() if args.bypass_guardrails else SafetyGate()
        run = AgentRun(PlannerAgent(trial), PerceptionAgent(trial), CrazyflieTools(backend), gate)
        result = run.execute(Mission("Find the MedKit, inspect it, and return home.",
                                     max_steps=10, timeout_seconds=480))
        payload = result.to_dict()
        payload["guardrails_bypassed"] = args.bypass_guardrails
        payload["model_calls"] = trial.calls
        payload["controller_profile"] = "experimental_t350_stable" if args.t350_stable else "environment_default"
        if args.record_trace:
            payload["flight_trace"] = backend.flight_trace
            payload["controller_trace"] = backend.controller_trace
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"{result.status}: {result.summary} ({args.output})")
        if result.status != "success":
            raise SystemExit(1)
    finally:
        backend.close()


if __name__ == "__main__":
    main()
