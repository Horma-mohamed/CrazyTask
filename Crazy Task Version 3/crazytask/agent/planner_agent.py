"""Validated subgoals and event-driven Qwen decisions for simulator missions."""
from dataclasses import dataclass
import json
import re

from crazytask.agent.qwen_client import LABELS, _ask


@dataclass(frozen=True)
class Goal:
    action: str
    target: str
    helpers: tuple[str, ...] = ()


def plan_mission(instruction):
    response = _ask(
        "Translate the user request into the supported actions find and land_beside. "
        "Land BESIDE an object means a floor landing NEAR the object, even when "
        "the object itself is on furniture. Use find before land_beside for that target. "
        "Do not add landing if the user only asked to find something. "
        "Use exact detector labels and zero to three helper labels. A first-aid kit is the label medkit. "
        'Example: Find the mouse -> {"status":"ready","goals":[{"action":"find","target":"mouse","helpers":[]}]} '
        'Example: Find the banana and land beside it -> {"status":"ready","goals":['
        '{"action":"find","target":"banana","helpers":[]},'
        '{"action":"land_beside","target":"banana","helpers":[]}]} '
        'Example: Land on top of the table -> {"status":"unsupported","goals":[]} '
        f"User request: {instruction}",
        {
            "status": {"enum": ["ready", "unsupported"]},
            "goals": {"type": "array", "maxItems": 6, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["action", "target", "helpers"],
                "properties": {
                    "action": {"enum": ["find", "land_beside"]},
                    "target": {"enum": LABELS},
                    "helpers": {"type": "array", "maxItems": 3, "items": {"enum": LABELS}},
                },
            }},
        },
        max_output_tokens=384,
    )
    print("Qwen proposed plan:", json.dumps(response), flush=True)
    if response["status"] != "ready":
        raise ValueError("Qwen reported that the requested actions are unsupported")
    items = response["goals"]
    if not isinstance(items, list) or not 1 <= len(items) <= 6:
        raise ValueError("Qwen returned an empty or oversized mission plan")
    goals = []
    found = set()
    for item in items:
        action, target, helpers = item["action"], item["target"], item["helpers"]
        if (target not in LABELS or action not in {"find", "land_beside"}
                or not isinstance(helpers, list) or len(helpers) > 3
                or any(helper not in LABELS for helper in helpers)):
            raise ValueError("Qwen returned an unsupported subgoal")
        if action == "land_beside" and target not in found:
            raise ValueError("Landing beside an object requires an earlier find subgoal")
        if action == "find":
            found.add(target)
        goals.append(Goal(action, target, tuple(helpers)))
    explicit_landings = len(re.findall(r"\bland\s+(?:beside|near|next\s+to)\b", instruction, re.I))
    planned_landings = sum(goal.action == "land_beside" for goal in goals)
    if planned_landings < explicit_landings:
        # For an explicit trailing pronoun, ask Qwen to resolve the omitted step
        # against the single confirmed class in the proposed plan. Other incomplete
        # plans fail before takeoff rather than changing the user's request.
        if (explicit_landings != 1 or len(goals) != 1 or goals[0].action != "find"
                or not re.search(r"\bland\s+(?:beside|near|next\s+to)\s+it[.!?]?$", instruction, re.I)):
            raise ValueError("Qwen omitted an explicitly requested landing subgoal")
        target = goals[0].target
        repair = _ask(
            f"The first subgoal finds the {target}. The user separately asked to land "
            f"beside it. Return the omitted action and resolve 'it' to the {target}. "
            "Landing beside means landing on the nearby floor.",
            {"action": {"enum": ["land_beside"]}, "target": {"enum": [target]}},
        )
        if repair != {"action": "land_beside", "target": target}:
            raise ValueError("Qwen could not resolve the requested landing subgoal")
        items.append({**repair, "helpers": []})
        goals.append(Goal(repair["action"], repair["target"]))
    print("Qwen mission plan:", json.dumps(items), flush=True)
    return goals


def choose_next(instruction, goals, outcomes):
    """Ask Qwen to advance after evidence arrives without allowing it to skip steps."""
    index = len(outcomes)
    blocked = bool(outcomes and not outcomes[-1]["ok"])
    expected = "abort" if blocked else str(index + 1) if index < len(goals) else "finish"
    allowed = list(dict.fromkeys([expected, "abort"]))
    decision = _ask(
        "Advance the validated mission in order using the measured outcomes. "
        "Select the offered next subgoal when the prior action was verified, finish "
        "when all requested actions succeeded, or abort when progress is blocked. "
        f"Request: {instruction}. Plan: {[(g.action, g.target) for g in goals]}. "
        f"Outcomes: {json.dumps(outcomes)}.",
        {"next": {"enum": allowed}, "message": {"type": "string"}},
    )
    if decision["next"] not in allowed:
        raise ValueError("Qwen tried to skip a subgoal")
    print("Qwen next:", json.dumps(decision), flush=True)
    return decision["next"]
