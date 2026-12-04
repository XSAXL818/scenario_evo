"""RSS 参数敏感性分析：用已保存轨迹在不同假设下重算安全余量。

用法：
  python -X utf8 scripts/rss_sensitivity.py --run outputs/periodic_llm_v8_v3_1hz_safety_stag
  python -X utf8 scripts/rss_sensitivity.py --run outputs/matrix_v1/online_full/case_000002/run_00 --grid quick

只读轨迹，不连接 CARLA，不调用模型。结论用于回答“RSS 判定在哪些假设下成立”。
"""
import argparse
import glob
import itertools
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario_evo.performance import RSS_V1, rss_safe_distance

GRID_FULL = {"reaction_time_s": (0.5, 1.0, 1.5, 2.0),
             "max_accel_mps2": (2.0, 4.0, 6.0),
             "ego_min_brake_mps2": (3.0, 4.0, 6.0),
             "front_max_brake_mps2": (3.0, 4.0, 6.0)}
GRID_QUICK = {"reaction_time_s": (0.5, 1.0, 1.5),
              "max_accel_mps2": (4.0,),
              "ego_min_brake_mps2": (4.0,),
              "front_max_brake_mps2": (4.0,)}


def load_result(directory):
    directory = Path(directory)
    candidate = directory / "cases" / "online_case" / "result.json"
    if candidate.is_file():
        return json.loads(candidate.read_text(encoding="utf-8"))
    raise SystemExit(f"找不到 result.json：{candidate}")


def min_margin(rows, start_s, config):
    """Recompute the worst RSS margin in the online window under one assumption set."""
    worst = None
    for row in rows:
        if row["time_s"] < start_s - 1e-6:
            continue
        ego_v = max(0.0, row.get("ego_speed_mps", 0.0))
        for actor in (row.get("actors") or {}).values():
            if actor["longitudinal_m"] <= 0 or abs(actor["lateral_m"]) >= actor["combined_half_width_m"]:
                continue
            gap = actor["bumper_gap_m"]
            if gap <= 0:
                continue
            front_v = max(0.0, ego_v - actor["closing_speed_mps"])
            margin = gap - rss_safe_distance(ego_v, front_v, config)
            worst = margin if worst is None else min(worst, margin)
    return worst


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", required=True, help="可重复传入多个运行目录")
    parser.add_argument("--grid", choices=["quick", "full"], default="quick")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    grid = GRID_QUICK if args.grid == "quick" else GRID_FULL
    runs = []
    for pattern in args.run:
        paths = [Path(item) for item in glob.glob(pattern)]
        runs.extend(paths if paths else [Path(pattern)])
    rows_out = []
    for run in runs:
        data = load_result(run)
        periodic = data.get("periodic") or {}
        start_s = (periodic.get("reference_state") or {}).get("time_s")
        if start_s is None:
            print("skip (no periodic reference):", run)
            continue
        for rho, a_max, b_ego, b_front in itertools.product(*grid.values()):
            config = {"reaction_time_s": rho, "max_accel_mps2": a_max,
                      "ego_min_brake_mps2": b_ego, "front_max_brake_mps2": b_front}
            margin = min_margin(data["trace"], start_s, config)
            rows_out.append({"run": str(run), "reaction_time_s": rho, "max_accel_mps2": a_max,
                             "ego_min_brake_mps2": b_ego, "front_max_brake_mps2": b_front,
                             "min_rss_margin_m": None if margin is None else round(margin, 4),
                             "violated": None if margin is None else margin < 0})
    baseline = [row for row in rows_out
                if row["reaction_time_s"] == RSS_V1["reaction_time_s"]
                and row["max_accel_mps2"] == RSS_V1["max_accel_mps2"]
                and row["ego_min_brake_mps2"] == RSS_V1["ego_min_brake_mps2"]
                and row["front_max_brake_mps2"] == RSS_V1["front_max_brake_mps2"]]
    report = {"schema": "rss-sensitivity-v1", "grid": args.grid,
              "baseline_assumptions": {key: RSS_V1[key] for key in
                                       ("reaction_time_s", "max_accel_mps2",
                                        "ego_min_brake_mps2", "front_max_brake_mps2")},
              "rows": rows_out, "baseline": baseline,
              "violation_rate": (sum(1 for row in rows_out if row["violated"]) / len(rows_out)
                                 if rows_out else None),
              "note": "RSS 参数是声明假设；不同假设下负余量的出现率即为该结论的敏感度。"}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'rho':>5} {'a_max':>6} {'b_ego':>6} {'b_front':>8} {'min_margin':>11} {'violated':>9}")
    for row in rows_out:
        print(f"{row['reaction_time_s']:>5} {row['max_accel_mps2']:>6} {row['ego_min_brake_mps2']:>6} "
              f"{row['front_max_brake_mps2']:>8} {str(row['min_rss_margin_m']):>11} {str(row['violated']):>9}")
    if rows_out:
        margins = [row["min_rss_margin_m"] for row in rows_out if row["min_rss_margin_m"] is not None]
        print(f"\n组合数={len(rows_out)} 负余量比例={report['violation_rate']:.3f} "
              f"余量中位数={statistics.median(margins):.3f} 最差={min(margins):.3f} 最好={max(margins):.3f}")


if __name__ == "__main__":
    main()
