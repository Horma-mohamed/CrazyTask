"""Summarize a viewer trial using simulator truth. Run with the CSV path."""
import csv
import json
import math
import sys
from pathlib import Path


def summarize(path):
    with Path(path).open() as log:
        rows = list(csv.DictReader(log))
    if not rows:
        raise ValueError('No logged pose samples')
    data = [{key: (val if key=='phase' else float(val)) for key,val in row.items()} for row in rows]
    flight = [r for r in data if r['phase'] not in ('takeoff','landing')]
    if not flight:
        raise ValueError('No airborne phase logged')
    end = flight[-1]
    error = max(abs(r['z']-2.4) for r in flight)
    move = any(r['phase']=='trajectory' for r in flight)
    turn = any(r['phase']=='rotate' for r in flight)
    final_error = math.hypot(end['x']-(2.6 if move else 2), end['y']-8)
    yaw_error = abs(math.degrees(math.remainder(end['yaw'] + (1.57 if turn else 0), math.tau)))
    ground = data[-1]['phase']=='landing' and data[-1]['z']<.06
    sensors = (not (turn or move) or end['frames']>flight[0]['frames']) and (
        not move or end['detections']>flight[0]['detections'])
    gap = max((b['sim_s']-a['sim_s'] for a,b in zip(data,data[1:])),default=0)
    return dict(file=str(path), peak_m=max(r['z'] for r in data),
                max_altitude_error_m=round(error,4), final_xy_error_m=round(final_error,4),
                final_yaw_error_deg=round(yaw_error,2), landed=ground,
                sim_s=data[-1]['sim_s'], wall_s=data[-1]['wall_s'],
                max_sample_gap_s=round(gap,3), frames=int(end['frames']-flight[0]['frames']),
                detector_messages=int(end['detections']-flight[0]['detections']),
                passed=ground and sensors and error<.10 and final_error<.10 and
                yaw_error<8 and gap<.5 and end['sim_s']>=14.9)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(json.dumps(summarize(name)))
