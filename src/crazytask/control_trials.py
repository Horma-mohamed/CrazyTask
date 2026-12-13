"""Run repeatable CrazySim flight maneuvers without a language model.

Run one maneuver per fresh simulator instance. A failed maneuver ends the trial;
its trace distinguishes loss of control from a model or camera delay.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time

from crazytask.cli import _load_project_env
from crazytask.core.models import ActionName, ProposedAction
from crazytask.safety.guardrails import SafetyGate
from crazytask.simulators.crazysim_adapter import CrazySimAdapter


def waypoints(maneuver: str, height: float = 0.5) -> list[tuple[float, float, float]]:
    """World-frame routes; every route returns to its takeoff position."""
    if maneuver == "hover":
        points = []
    elif maneuver == "straight":
        points = [(0.5, 0), (0, 0)]
    elif maneuver == "lateral":
        points = [(0, 0.5), (0, 0)]
    elif maneuver == "reversal":
        points = [(0.5, 0), (0, 0), (0.5, 0), (0, 0)]
    elif maneuver == "square":
        points = [(0.5, 0), (0.5, 0.5), (0, 0.5), (0, 0)]
    elif maneuver == "circle":
        # The leftmost point is home; a complete lap begins and ends there.
        points = [(0.35 + 0.35 * math.cos(math.pi + 2 * math.pi * i / 16),
                   0.35 * math.sin(math.pi + 2 * math.pi * i / 16))
                  for i in range(1, 17)]
        points[-1] = (0, 0)
    else:
        raise ValueError(f"Unknown maneuver: {maneuver}")
    return [(x, y, height) for x, y in points]


def flight_metrics(trace: list[dict], flight_start: int, flight_end: int) -> dict:
    """Summarize measured flight state before a commanded landing starts."""
    samples = trace[flight_start:flight_end]
    speeds = [row["measured_speed_mps"] for row in samples
              if row["measured_speed_mps"] is not None]
    return {
        "samples": len(samples),
        "minimum_altitude_m": min((row["stateEstimate.z"] for row in samples), default=None),
        "maximum_speed_mps": max(speeds, default=None),
        "tumble_or_lock_samples": sum(bool(row["supervisor.info"] & (32 | 64)) for row in samples),
        "lowest_motor_m1": min((row["motor.m1"] for row in samples), default=None),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("maneuver", choices=("hover", "straight", "lateral", "reversal", "square", "circle",
                                              "yaw_scan"))
    parser.add_argument("--speed", type=float, default=0.10, help="Requested waypoint speed in m/s")
    parser.add_argument("--t350-braking", action="store_true",
                        help="Apply the experimental T350 Mellinger gain and thrust profile")
    parser.add_argument("--t350-stable", action="store_true",
                        help="Try the T350 profile with softer vertical feedback")
    parser.add_argument("--hover-seconds", type=float, default=5.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 0.03 <= args.speed <= 0.20:
        parser.error("--speed must be between 0.03 and 0.20 m/s")
    if args.t350_braking and args.t350_stable:
        parser.error("Choose only one T350 controller profile")
    if not 1 <= args.hover_seconds <= 30:
        parser.error("--hover-seconds must be between 1 and 30")
    _load_project_env()
    result = {"kind": "scripted_control_trial", "started_utc": datetime.now(timezone.utc).isoformat(),
              "maneuver": args.maneuver, "speed_mps": args.speed,
              "controller_profile": ("experimental_t350_stable" if args.t350_stable else
                                     "experimental_t350_braking" if args.t350_braking else "environment_default"),
              "steps": [], "passed": False}
    adapter = None
    flight_start = flight_end = 0
    try:
        adapter = CrazySimAdapter(move_speed=args.speed, record_trace=True,
                                  t350_braking=args.t350_braking,
                                  t350_stable=args.t350_stable,
                                  startup_status=lambda message: print(message, flush=True))
        gate = SafetyGate()
        home = adapter.home_position
        if adapter.observe("control", include_image=False).airborne:
            raise RuntimeError("Start each control trial with the drone on the ground")
        route = [ProposedAction(ActionName.TAKEOFF, {"height": 0.5})]
        if args.maneuver == "yaw_scan":
            route += [ProposedAction(ActionName.MOVE_TO_WAYPOINT,
                                     {"x": home[0], "y": home[1], "z": 0.5, "yaw_rad": yaw})
                      for yaw in (math.pi / 2, -math.pi / 2, math.pi, 0.0)]
        else:
            route += [ProposedAction(ActionName.MOVE_TO_WAYPOINT,
                                     {"x": home[0] + x, "y": home[1] + y, "z": z})
                      for x, y, z in waypoints(args.maneuver)]
        for action in route:
            observation = adapter.observe("control", include_image=False)
            approved, reason = gate.validate(action, observation)
            if not approved:
                raise RuntimeError(f"Safety gate rejected {action.name.value}: {reason}")
            before = observation.position
            started = time.monotonic()
            ok, message = adapter.execute(action, "control")
            after = adapter.observe("control", include_image=False).position
            step = {"action": action.to_dict(), "ok": ok, "message": message,
                    "before": before, "after": after,
                    "duration_seconds": time.monotonic() - started}
            result["steps"].append(step)
            print(f"{action.name.value}: {message}", flush=True)
            if not ok:
                raise RuntimeError(message)
            if action.name == ActionName.TAKEOFF:
                flight_start = len(adapter.flight_trace)
                # Hold after takeoff before asking for a lateral maneuver.
                time.sleep(args.hover_seconds)
                hover = adapter.observe("control", include_image=False).position
                step["after_hover"] = hover
                if math.dist(hover, (home[0], home[1], 0.5)) > 0.15:
                    raise RuntimeError(f"Hover drifted beyond 0.15 m: {hover}")
        flight_end = len(adapter.flight_trace)
        result["flight_metrics"] = flight_metrics(adapter.flight_trace, flight_start, flight_end)
        if result["flight_metrics"]["minimum_altitude_m"] < 0.18:
            raise RuntimeError("Drone descended below 0.18 m before landing")
        if result["flight_metrics"]["tumble_or_lock_samples"]:
            raise RuntimeError("Firmware reported a tumble or lock before landing")
        ok, message = adapter.execute(ProposedAction(ActionName.LAND), "control")
        result["steps"].append({"action": "land", "ok": ok, "message": message})
        if not ok:
            raise RuntimeError(message)
        result["passed"] = True
    except (Exception, KeyboardInterrupt) as exc:
        result["error"] = str(exc) or type(exc).__name__
    finally:
        if adapter is not None:
            if not result["passed"]:
                try:
                    if adapter.observe("control", include_image=False).airborne:
                        ok, message = adapter.execute(ProposedAction(ActionName.LAND), "control")
                        result["recovery"] = {"ok": ok, "message": message}
                except Exception as exc:
                    result["recovery"] = {"ok": False, "message": str(exc)}
            result["trace"] = adapter.flight_trace
            result["controller_trace"] = adapter.controller_trace
            result.setdefault("flight_metrics", flight_metrics(adapter.flight_trace, flight_start,
                                                                flight_end or len(adapter.flight_trace)))
            adapter.close()
        output = args.output or Path(f"results/control-{args.maneuver}-{int(time.time())}.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"{'PASS' if result['passed'] else 'FAIL'}: {output}", flush=True)
        if not result["passed"]:
            print(result.get("error", "Unknown failure"), flush=True)
            raise SystemExit(1)


if __name__ == "__main__":
    main()
