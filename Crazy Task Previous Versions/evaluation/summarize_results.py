"""Summarize JSONL trial records emitted by run_trials.py."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="results/mock_trials.jsonl")
    args = parser.parse_args()
    path = Path(args.input)
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not records:
        print("No trial records found.")
        return

    successes = sum(record["result"]["status"] == "success" for record in records)
    # The result counts loop iterations, including any iterations spent rejecting a proposal.
    mean_steps = sum(record["result"]["steps"] for record in records) / len(records)
    print(f"Trials: {len(records)}")
    print(f"Successes: {successes}/{len(records)} ({successes / len(records):.1%})")
    executed = sum(
        event["kind"] in ("action_executed", "action_failed")
        for record in records for event in record["result"]["events"]
    )
    print(f"Mean planning iterations: {mean_steps:.2f}")
    print(f"Mean attempted tool executions: {executed / len(records):.2f}")
    print("Note: label mock results as harness-development results, not VLA performance.")


if __name__ == "__main__":
    main()
