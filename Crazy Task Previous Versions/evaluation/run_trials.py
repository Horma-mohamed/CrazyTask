"""Run deterministic mock scenarios and save JSONL records.

These runs exercise the harness only. They are not LLM or CrazySim flight results.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from crazytask.agents.mission_parser import MissionParser
from crazytask.agents.perception_agent import PerceptionAgent
from crazytask.agents.planner_agent import PlannerAgent
from crazytask.core.models import Mission
from crazytask.harness.agent_run import AgentRun
from crazytask.providers.mock_planner import MockPlannerProvider
from crazytask.providers.mock_perception import MockPerceptionProvider
from crazytask.simulators.mock_simulator import MockCrazyflieSimulator
from crazytask.tools.crazyflie_tools import CrazyflieTools


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results/mock_trials.jsonl")
    args = parser.parse_args()

    mission = MissionParser().parse("Find MedKit, inspect it, and return Home.")
    # Hold mission text fixed while varying the target position and resetting the mock between trials.
    target_positions = [(1.0, 0.0, 0.5), (0.0, 1.0, 0.5), (-1.0, 0.0, 0.5), (0.0, -1.0, 0.5)]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("w", encoding="utf-8") as stream:
        for index, target_position in enumerate(target_positions, start=1):
            simulator = MockCrazyflieSimulator(target_position=target_position)
            agent = AgentRun(
                PlannerAgent(MockPlannerProvider()),
                PerceptionAgent(MockPerceptionProvider()),
                CrazyflieTools(simulator),
            )
            result = agent.execute(mission)
            record = {
                "scenario_id": f"mock_target_{index}",
                "target_position": target_position,
                "provider": "mock_deterministic",
                "result": result.to_dict(),
            }
            stream.write(json.dumps(record) + "\n")
            print(f"{record['scenario_id']}: {result.status} ({result.steps} planning iterations)")
    print(f"Wrote mock development runs to {output}")


if __name__ == "__main__":
    main()
