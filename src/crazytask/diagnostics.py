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


def approach_waypoint(position, distance):
    """Straight-on calibration scene: the front ray points along world +X."""
    if not 0.25 <= distance <= 1.50:
        raise ValueError(f"Front surface outside the approach test range: {distance:.3f} m")
    x, y, _ = position
    return {"x": x + distance - 0.30, "y": y, "z": 0.5}


def verify_clearance(adapter, record, hold_seconds=3):
    """Require consecutive fresh measurements of clearance and low 3D speed."""
    previous, old_pose, _ = adapter.approach_sample()
    stable_since = None
    samples = record["approach_hold_samples"] = []
    deadline = time.monotonic() + hold_seconds + 12
    while time.monotonic() < deadline:
        time.sleep(0.25)
        stamp, pose, gap = adapter.approach_sample()
        elapsed = stamp - previous
        if elapsed <= 0:
            continue
        speed = math.dist(pose, old_pose) / elapsed
        samples.append({"gap_m": gap, "position": pose, "speed_mps": speed})
        if gap < 0.20 or pose[2] < 0.2:
            raise RuntimeError("Clearance or altitude too low during approach hold")
        if elapsed <= 0.5 and abs(gap - 0.30) <= 0.05 and speed <= 0.05:
            if stable_since is None:
                stable_since = stamp
            if stamp - stable_since >= hold_seconds:
                return
        else:
            stable_since = None
        previous, old_pose = stamp, pose
    raise RuntimeError(f"Drone did not hold 0.30 m clearance at low speed for {hold_seconds} seconds")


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
    parser.add_argument("--experimental-braking", action="store_true",
                        help="Use the experimental T350 controller tuning for a MedKit test")
    parser.add_argument("--t350-stable", action="store_true",
                        help="Use the tuned T350 controller profile for this flight check")
    parser.add_argument("--hold-seconds", type=float, default=3,
                        help="Required stable hold in the MedKit approach test (default: 3)")
    parser.add_argument("--medkit-approach", action="store_true",
                        help="Test a 30 cm front-sensor gap in the unobstructed, aligned MedKit scene")
    args = parser.parse_args()
    if args.experimental_braking and not args.medkit_approach:
        parser.error("--experimental-braking requires --medkit-approach")
    if args.experimental_braking and args.t350_stable:
        parser.error("Choose one T350 controller profile")
    if args.medkit_approach:
        if not 0 < args.hold_seconds <= 60:
            parser.error("--hold-seconds must be greater than zero and at most 60")
        if not args.fly or args.hover_only:
            parser.error("--medkit-approach requires --fly and a horizontal route")
        args.move_speed = min(args.move_speed, 0.08)
    if args.hover_only and not args.fly:
        parser.error("--hover-only requires --fly")
    if not 0 < args.waypoint_distance <= 1.0:
        parser.error("--waypoint-distance must be greater than zero and at most 1.0")
    if not 0 < args.move_speed <= 0.5:
        parser.error("--move-speed must be greater than zero and at most 0.5")
    if not 0 <= args.settle_seconds <= 60:
        parser.error("--settle-seconds must be between zero and 60")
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
        adapter = CrazySimAdapter(move_speed=args.move_speed, front_range=args.medkit_approach,
                                  t350_braking=args.experimental_braking,
                                  t350_stable=args.t350_stable)
        if args.t350_stable:
            result.update(controller="Tuned T350 controller profile", mass_kg=0.0379)
        if args.medkit_approach:
            if args.experimental_braking:
                result.update(controller="Experimental T350 Mellinger braking profile", mass_kg=0.0379)
            result["requested_gap_m"] = 0.30
            result["required_hold_seconds"] = args.hold_seconds
            result.pop("waypoint_distance_m")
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
            if args.medkit_approach and action.name == ActionName.MOVE_TO_WAYPOINT:
                _, pose, distance = adapter.approach_sample()
                result["starting_front_range_m"] = distance
                action = ProposedAction(action.name, approach_waypoint(pose, distance))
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
            if args.medkit_approach and action.name == ActionName.MOVE_TO_WAYPOINT:
                verify_clearance(adapter, record, args.hold_seconds)
            if action.name == ActionName.TAKEOFF and args.settle_seconds:
                # Let the firmware finish the takeoff trajectory before issuing a
                # horizontal trajectory; the pause is part of the recorded setup.
                samples = record["hover_samples"] = []
                started_hover = time.monotonic()
                while time.monotonic() - started_hover < args.settle_seconds:
                    remaining = args.settle_seconds - (time.monotonic() - started_hover)
                    time.sleep(max(0, min(0.25, remaining)))
                    pose = adapter.observe("diagnostic", include_image=False).position
                    samples.append({"seconds": time.monotonic() - started_hover, "position": pose})
                    if args.hover_only and math.dist(pose, (x, y, 0.5)) > 0.15:
                        raise RuntimeError(f"Hover left the 0.15 m tolerance: {pose}")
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
            if args.medkit_approach:
                result["flight_trace"] = adapter.approach_trace
        output = Path(args.output or f"results/connection-{time.time_ns()}.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        print(f"Saved {output}")
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
