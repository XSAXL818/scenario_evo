"""打印 merge 探针的横向轨迹，便于诊断换道执行是否到位。

用法：python -X utf8 scripts/show_merge_probe.py --probe outputs/probe_merge/merge_probe.json
"""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.probe).read_text(encoding="utf-8"))
    start = data.get("scheduled_start_s") or 0.0
    print(f"merge_at_index={data['merge_at_index']} speed={data['merge_speed_mps']} "
          f"valid={data['valid']} collision={data['any_collision']} merged={data['merged']}")
    print(f"{'t':>6} {'side_lat':>9} {'side_lon':>9} {'gap':>8} {'side_v':>7} {'ego_v':>7} {'ego_prog':>9}")
    for sample in data.get("samples", []):
        if sample["time_s"] < start - 1e-6:
            continue
        cells = []
        for key, width in (("side_route_lateral_m", 9), ("side_longitudinal_m", 9),
                           ("side_bumper_gap_m", 8), ("side_speed_mps", 7),
                           ("ego_speed_mps", 7), ("ego_progress_m", 9)):
            value = sample.get(key)
            cells.append("—".rjust(width) if value is None else f"{value:{width}.3f}")
        print(f"{sample['time_s']:6.2f} " + " ".join(cells))


if __name__ == "__main__":
    main()
