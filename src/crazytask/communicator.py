"""Run Qwen's object lookup before handing a task to a flight agent."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from crazytask.agents.communicator_agent import CommunicatorAgent, QwenTargetExtractor


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", help="User's original natural-language task")
    parser.add_argument("--model", default="qwen3-vl:2b-instruct")
    parser.add_argument("--output", type=Path, help="Save the prepared task as JSON")
    args = parser.parse_args()
    result = CommunicatorAgent(extractor=QwenTargetExtractor(model=args.model)).prepare(args.task)
    payload = result.to_dict()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
