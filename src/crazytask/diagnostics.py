"""Measure the simulator connection before introducing camera or model decisions.

Run with --fly to execute a short, deterministic route in CrazySim. Each record
contains measured estimator positions and wall-clock durations for the report.
"""

import argparse
import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from crazytask.cli import _load_project_env
from crazytask.core.models import ActionName, ProposedAction
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.crazysim_adapter import CrazySimAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fly", action="store_true", help="Execute the simulator-only flight check")
    parser.add_argument("--hover-only", action="store_true",
                        help="Take off, observe the hover, then land without a horizontal move")
    parser.add_argument("--waypoint-distance", type=float, default=0.5,
                        help="Horizontal test distance in meters (default: 0.5)")
    parser.add_argument("--move-speed", type=float, default=0.2,
                        help="Requested waypoint speed in meters per second (default: 0.2)")
    parser.add_argument("--settle-seconds", type=float, default=2.0,
                        help="Pause after takeoff before moving (default: 2)")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    if args.hover_only and not args.fly:
        parser.error("--hover-only requires --fly")
    if not 0 < args.waypoint_distance <= 1.0:
        parser.error("--waypoint-distance must be greater than zero and at most 1.0")
    if not 0 < args.move_speed <= 0.5:
        parser.error("--move-speed must be greater than zero and at most 0.5")
    if not 0 <= args.settle_seconds <= 10:
        parser.error("--settle-seconds must be between zero and 10")
    _load_project_env()
    adapter = None
    gate = SafetyGate()
    records = []
    result = {"kind": "scripted_simulator_check", "started_utc": datetime.now(timezone.utc).isoformat(),
              "uri": os.getenv("CRAZYSIM_URI", "udp://127.0.0.1:19850"), "controller": os.getenv("CRAZYSIM_CONTROLLER", "firmware default"),
              "mass_kg": os.getenv("CRAZYSIM_MASS_KG"),
              "waypoint_distance_m": args.waypoint_distance, "move_speed_mps": args.move_speed,
              "settle_seconds": args.settle_seconds, "hover_only": args.hover_only,
              "steps": records, "passed": False}
    try:
        adapter = CrazySimAdapter(move_speed=args.move_speed)
        initial = adapter.observe("diagnostic", include_image=False)
        result["initial_position"] = initial.position
        if args.fly and initial.airborne:
            raise RuntimeError("Start the flight check with the simulated drone on the ground")
        x, y, _ = adapter.home_position
        route = [
            ProposedAction(ActionName.TAKEOFF, {"height": 0.5}),
            *([] if args.hover_only else [
                ProposedAction(ActionName.MOVE_TO_WAYPOINT, {"x": x + args.waypoint_distance, "y": y, "z": 0.5}),
                ProposedAction(ActionName.RETURN_HOME),
            ]),
            ProposedAction(ActionName.LAND),
        ] if args.fly else []
        for action in route:
            before = adapter.observe("diagnostic", include_image=False)
            approved, reason = gate.validate(action, before)
            if not approved:
                # A rejection is still a measured step. Without its pose, a
                # post-takeoff drift looks like an unexplained validation error.
                rejected = {"action": action.to_dict(), "ok": False,
                            "message": f"Safety gate rejected action: {reason}",
                            "before": before.position,
                            "controller_telemetry": dict(adapter.telemetry)}
                if action.name == ActionName.MOVE_TO_WAYPOINT:
                    target = tuple(action.arguments[axis] for axis in "xyz")
                    rejected["waypoint_error_m"] = math.dist(before.position, target)
                records.append(rejected)
                raise RuntimeError(reason)
            started = time.monotonic()
            ok, message = adapter.execute(action, "diagnostic")
            after = adapter.observe("diagnostic", include_image=False)
            record = {"action": action.to_dict(), "ok": ok, "message": message,
                      "duration_seconds": time.monotonic() - started,
                      "before": before.position, "after": after.position,
                      "controller_telemetry": adapter.telemetry}
            if action.name == ActionName.MOVE_TO_WAYPOINT:
                target = tuple(action.arguments[axis] for axis in "xyz")
                record["waypoint_error_m"] = math.dist(after.position, target)
            records.append(record)
            if not ok:
                raise RuntimeError(message)
            if action.name == ActionName.TAKEOFF and args.settle_seconds:
                # Let the firmware finish the takeoff trajectory before issuing a
                # horizontal trajectory; the pause is part of the recorded setup.
                time.sleep(args.settle_seconds)
                settled = adapter.observe("diagnostic", include_image=False)
                record["after_settle"] = settled.position
                record["after_settle_telemetry"] = dict(adapter.telemetry)
        result["passed"] = True
    except (Exception, KeyboardInterrupt) as exc:
        result["error"] = str(exc) or type(exc).__name__
    finally:
        # An interrupted experiment should still attempt a landing. Record the
        # attempt separately so recovery cannot inflate the successful run count.
        if args.fly and adapter is not None:
            try:
                if adapter.observe("diagnostic", include_image=False).airborne:
                    ok, message = adapter.execute(ProposedAction(ActionName.LAND), "diagnostic")
                    result["recovery"] = {"ok": ok, "message": message}
            except Exception as exc:
                result["recovery"] = {"ok": False, "message": str(exc)}
        if adapter is not None:
            adapter.close()
        output = Path(args.output or f"results/connection-{time.time_ns()}.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        print(f"Saved {output}")
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
