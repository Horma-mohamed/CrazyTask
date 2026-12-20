"""Search nearby observed landmarks together and inspect from stable viewpoints."""
import math


def make_regions(clusters, tried, position, helpers, limit=12):
    radius = 1.0
    points = [(label, tuple(map(float, point))) for label, group in clusters.items()
              for point in group]
    # Prefer anchoring overlapping neighborhoods on task-relevant landmarks.
    points.sort(key=lambda item: (item[0] not in helpers, math.dist(position, item[1]), item))
    regions = {}
    remaining = set(range(len(points)))
    for index, (_, center) in enumerate(points):
        if index not in remaining:
            continue
        nearby = [i for i in sorted(remaining)
                  if math.dist(points[i][1][:2], center[:2]) <= radius
                  and abs(points[i][1][2] - center[2]) <= radius]
        remaining.difference_update(nearby)
        # Compare members too so a new centroid inside a visited area cannot restart it.
        if any(math.dist(points[i][1][:2], old[:2]) <= radius
               and abs(points[i][1][2] - old[2]) <= radius
               for old in tried for i in nearby):
            continue
        members = [points[i] for i in nearby]
        regions[str(len(regions) + 1)] = members
        if len(regions) == limit:
            break
    return regions
