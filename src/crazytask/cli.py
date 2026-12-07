"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from crazytask.agents.mission_parser import MissionParser
from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.harness.agent_run import AgentRun
from crazytask.providers.http_planner import GenericHTTPPlannerProvider
from crazytask.providers.http_perception import GenericHTTPPerceptionProvider
from crazytask.providers.mock_perception import MockPerceptionProvider
from crazytask.providers.mock_planner import MockPlannerProvider
from crazytask.simulators.crazysim_adapter import CrazySimAdapter
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.tools.crazyflie_tools import CrazyflieTools


def _load_project_env() -> None:
    """Load a local .env file without replacing explicitly exported variables."""
    env_path = Path(__file__).resolve().parents[2].parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key, value = key.strip(), value.strip()
        if value.startswith(("'", '"')) and value.endswith(value[0]):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def main() -> None:
    _load_project_env()
    parser = argparse.ArgumentParser(description="Run a CrazyTask mission")
    parser.add_argument("--simulator", choices=("crazysim", "mock"), default="crazysim")
    parser.add_argument("--mission", default="Find MedKit, inspect it, and return Home.")
    parser.add_argument("--target", default="MedKit")
    parser.add_argument("--home", default="Home")
    parser.add_argument("--planner-provider", choices=("mock", "http"), default="http")
    parser.add_argument("--perception-provider", choices=("mock", "http"), default="http")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output", type=Path, help="Save the run trace as JSON")
    args = parser.parse_args()

    # Select the planner and vision backends independently so local smoke runs can use mocks.
    planner_provider = MockPlannerProvider() if args.planner_provider == "mock" else GenericHTTPPlannerProvider.from_environment()
    perception_provider = (
        MockPerceptionProvider()
        if args.perception_provider == "mock"
        else GenericHTTPPerceptionProvider.from_environment()
    )
    mission = MissionParser().parse(
        args.mission,
        target_name=args.target,
        home_name=args.home,
        max_steps=args.max_steps,
        timeout_seconds=args.timeout,
    )
    planner = PlannerAgent(planner_provider)
    backend = CrazySimAdapter() if args.simulator == "crazysim" else MockCrazyflieSimulator()
    tools = CrazyflieTools(backend)
    # Release the simulator connection even if running the mission or printing the result fails.
    try:
        result = AgentRun(planner, PerceptionAgent(perception_provider), tools).execute(mission)
        payload = result.to_dict()
        payload["configuration"] = {"simulator": args.simulator,
                                    "planner_provider": args.planner_provider,
                                    "perception_provider": args.perception_provider,
                                    "planner_model": getattr(planner_provider, "model", "mock"),
                                    "perception_model": getattr(perception_provider, "model", "mock")}
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(json.dumps(payload, indent=2))
    finally:
        close = getattr(backend, "close", None)
        if close is not None:
            close()


if __name__ == "__main__":
    main()

