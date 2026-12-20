"""Export simulator logs as synthetic episodes and one evaluation row per run."""
import argparse
import csv
import json
from pathlib import Path
import re


RECORDS = {"Observation: ": "observations", "Qwen mission plan: ": "plan",
           "Subgoal outcome: ": "outcomes", "Qwen next: ": "decisions"}
COMMAND = re.compile(r"\[([0-9]+(?:\.[0-9]+)?)\] \[crazyflie_server\]: \[cf_1\] "
                     r"(takeoff|go_to|start_trajectory|land)\((.*)\)")


def parse_episode(log):
    episode = {"run": log.stem, "scene": "baseline", "instruction": "",
               "observations": [], "plan": [], "outcomes": [], "decisions": [],
               "commands": [], "success": False, "recovery_verified": False,
               "result": "incomplete"}
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("User: "):
            episode["instruction"] = line.removeprefix("User: ")
        elif line.startswith("Scene: "):
            episode["scene"] = line.removeprefix("Scene: ").split(";", 1)[0]
            if "; " in line:
                episode["scene_metadata"] = line.split("; ", 1)[1]
        elif line == "Mission complete.":
            episode.update(success=True, result="completed")
        elif line == "Mission ended with unfinished goals.":
            episode["result"] = "unfinished"
        elif line == "Recovery touchdown verified.":
            episode["recovery_verified"] = True
        else:
            for prefix, key in RECORDS.items():
                if line.startswith(prefix):
                    try:
                        value = json.loads(line[len(prefix):])
                    except json.JSONDecodeError:
                        break
                    if key == "plan":
                        episode[key] = value
                    else:
                        episode[key].append(value)
                    break
            command = COMMAND.search(line)
            if command:
                episode["commands"].append({"wall_timestamp": float(command[1]),
                    "action": command[2], "parameters": command[3]})
    return episode


def export(logs, output):
    output.mkdir(parents=True, exist_ok=True)
    episodes = [parse_episode(path) for path in logs]
    with (output / "episodes.jsonl").open("w", encoding="utf-8") as stream:
        for item in episodes:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    fields = ("run", "scene", "instruction", "result", "success", "recovery_verified",
              "flight_commands", "wall_seconds_between_commands", "observations")
    with (output / "evaluation.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for item in episodes:
            row = {name: item[name] for name in fields[:6]}
            commands = item["commands"]
            elapsed = commands[-1]["wall_timestamp"] - commands[0]["wall_timestamp"] if len(commands) > 1 else ""
            row.update(flight_commands=len(commands), wall_seconds_between_commands=elapsed,
                       observations=len(item["observations"]))
            writer.writerow(row)
    print(f"Exported {len(episodes)} episodes to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    export(args.logs, args.out)
