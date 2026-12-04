"""换道动作探针：用脚本化周期钩子强制发 merge 命令，验证车是否真的并入自车车道。

用法：
  python -X utf8 scripts/probe_merge.py --case outputs/experiment_cases_cutin/cases/case_000001/scenario.json
  python -X utf8 scripts/probe_merge.py --case ... --merge-at 2 --merge-speed 1.5 --out outputs/probe_merge

不调用模型。输出每个决策点上侧车的横向偏移，以及并入后是否贴近自车车道中心。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.bootstrap import activate

activate()
from scenario_evo.periodic_campaign import build_pending_case
from scenario_evo.suite_domain import validate_case
from scenario_evo.suite_runtime import SuiteRuntime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--merge-at", type=int, default=2, help="第几个决策点开始发 merge")
    parser.add_argument("--merge-speed", type=float, default=1.5)
    parser.add_argument("--follow-speed", type=float, default=1.5)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=8.0)
    parser.add_argument("--start-mode", default="events_complete",
                        choices=["stopped", "events_complete"],
                        help="cutin_online 必须用 events_complete，否则侧车会落在自车后方")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "probe_merge")
    args = parser.parse_args()

    base = validate_case(json.loads(Path(args.case).read_text(encoding="utf-8")))
    case = build_pending_case(base, args.interval, args.duration, args.start_mode)
    ids = [actor["id"] for actor in case["actors"]]
    side_ids = [actor["id"] for actor in case["actors"]
                if actor.get("role") == "adjacent_lane_vehicle"]
    if len(side_ids) != 1:
        raise SystemExit(f"探针要求恰好一辆 adjacent_lane_vehicle，实际 {side_ids}")
    side_id = side_ids[0]
    other_ids = [aid for aid in ids if aid != side_id]

    def hold_others():
        return [{"actor": aid, "action": {"type": "hold"}} for aid in other_ids]

    log = []

    def hook(payload):
        index = payload["index"]
        if index < args.merge_at:
            commands = hold_others() + [{"actor": side_id, "action": {"type": "hold"}}]
            reason = "等待：背景车保持制动"
        elif index == args.merge_at:
            commands = hold_others() + [{"actor": side_id, "action": {
                "type": "merge", "speed_mps": args.merge_speed}}]
            reason = "探针：强制侧车以 merge 动作并入自车车道"
        else:
            commands = hold_others() + [{"actor": side_id, "action": {
                "type": "follow", "speed_mps": args.follow_speed}}]
            reason = "探针：并入后保持跟车"
        log.append({"index": index, "time_s": payload["time_s"], "commands": commands})
        return {"reason": reason, "commands": commands}

    result = SuiteRuntime().run(case, periodic_hook=hook)
    trace = result["trace"]
    start_s = result["periodic"]["reference_state"]["time_s"]
    samples = []
    for row in trace:
        if row["time_s"] < start_s - 1e-6:
            continue
        side = (row.get("actors") or {}).get(side_id) or {}
        samples.append({"time_s": row["time_s"],
                        "side_route_lateral_m": side.get("route_lateral_m"),
                        "side_longitudinal_m": side.get("longitudinal_m"),
                        "side_bumper_gap_m": side.get("bumper_gap_m"),
                        "side_speed_mps": side.get("speed_mps"),
                        "ego_speed_mps": row.get("ego_speed_mps"),
                        "ego_progress_m": row.get("progress_m")})
    after = [s for s in samples if s["side_route_lateral_m"] is not None]
    lateral_after_merge = [abs(s["side_route_lateral_m"]) for s in after
                           if s["time_s"] >= start_s + args.merge_at * args.interval]
    report = {
        "schema": "merge-probe-v1",
        "case": args.case,
        "actor_ids": ids,
        "side_actor": side_id,
        "merge_at_index": args.merge_at,
        "merge_speed_mps": args.merge_speed,
        "valid": result.get("valid"),
        "any_collision": result.get("any_collision"),
        "stop_reason": result["periodic"].get("stop_reason"),
        "scheduled_start_s": result["periodic"].get("scheduled_start_s"),
        "initial_abs_lateral_m": None if not after else round(abs(after[0]["side_route_lateral_m"]), 3),
        "min_abs_lateral_after_merge_m": None if not lateral_after_merge else round(min(lateral_after_merge), 3),
        "final_abs_lateral_m": None if not lateral_after_merge else round(lateral_after_merge[-1], 3),
        "merged": bool(lateral_after_merge and min(lateral_after_merge) < 1.0),
        "collision_events": result.get("collision_events") or [],
        "background_collision_events": result.get("background_collision_events") or [],
        "decisions": log,
        "samples": samples,
        "note": "merged 表示侧车横向偏移曾进入自车车道中心 1 m 以内；这是执行层验证，不是模型能力评估。",
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "merge_probe.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"valid={report['valid']} collision={report['any_collision']} "
          f"merged={report['merged']} start={report['scheduled_start_s']}")
    print(f"lateral: initial={report['initial_abs_lateral_m']} "
          f"min_after={report['min_abs_lateral_after_merge_m']} final={report['final_abs_lateral_m']}")
    print("PROBE:", args.out / "merge_probe.json")


if __name__ == "__main__":
    main()
