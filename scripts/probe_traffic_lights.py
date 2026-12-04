"""检查地图里信号灯与现有案例路线的距离，判断规则维度是否可测。

用法：python -X utf8 scripts/probe_traffic_lights.py [--case <scenario.json> ...]
"""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.bootstrap import activate

activate()
import carla


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", action="append", default=[])
    args = parser.parse_args()
    client = carla.Client("127.0.0.1", 2100)
    client.set_timeout(20)
    world = client.get_world()
    landmarks = world.get_map().get_all_landmarks()
    light_ids = sorted({lm.id for lm in landmarks if "traffic_light" in lm.name.lower()})
    print(f"map={world.get_map().name} landmarks={len(landmarks)} traffic_light_ids={len(light_ids)}")

    lights = list(world.get_actors().filter("traffic.traffic_light*"))
    print(f"spawned traffic light actors={len(lights)}")
    stop_points = []
    for light in lights:
        for wp in light.get_stop_waypoints():
            loc = wp.transform.location
            stop_points.append((light.id, loc.x, loc.y, light.get_state()))
    print(f"stop waypoints={len(stop_points)}")
    for item in stop_points[:10]:
        print("   ", item)

    for case_path in args.case:
        case = json.loads(Path(case_path).read_text(encoding="utf-8"))
        route = case.get("route") or []
        if not route:
            continue
        nearest = None
        for light_id, x, y, state in stop_points:
            for index, pose in enumerate(route):
                dist = math.dist((pose["x"], pose["y"]), (x, y))
                if nearest is None or dist < nearest[0]:
                    nearest = (dist, light_id, index, state)
        print(f"{Path(case_path).parent.name}: nearest stop line "
              f"{'none' if nearest is None else f'{nearest[0]:.1f}m at route index {nearest[2]} (light {nearest[1]}, {nearest[3]})'}")


if __name__ == "__main__":
    main()
