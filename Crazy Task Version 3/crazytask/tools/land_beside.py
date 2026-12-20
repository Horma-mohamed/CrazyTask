"""Execute and verify the land-beside subgoal."""

import math

from crazytask.flight.landing import approach, descend_and_verify, landing_sites


def land_beside(cf, target, bounds, altitude):
    for xy in landing_sites(cf.octree, target, bounds, cf.get_position(), altitude):
        if approach(cf, xy, altitude):
            return {"ok": descend_and_verify(cf, xy), "site": list(xy),
                    "target_offset_m": round(math.dist(xy, target[:2]), 2)}
    return {"ok": False, "reason": "No reachable clear floor approach beside target"}
