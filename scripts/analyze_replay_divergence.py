"""逐帧定位原始运行与无模型回放的分叉点，供继续审计使用。

用法：
  python -X utf8 scripts/analyze_replay_divergence.py --original <result.json> --replay <replay_XX.json>

只读分析，不修改任何产物，不调用模型。
"""
import argparse
import json
from pathlib import Path

ACTORS = ("lead", "merging")
FIELDS = ("throttle", "brake", "steer")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def index_by_time(result):
    return {round(row["time_s"], 4): row for row in result["trace"]}


def first_npc_command_divergence(original, replay):
    for left, right in zip(original["trace"], replay["trace"]):
        a = left.get("npc_execution") or {}
        b = right.get("npc_execution") or {}
        if set(a) != set(b):
            return {"time_s": left["time_s"], "reason": "actor_set_mismatch"}
        for aid in a:
            for field in FIELDS:
                if a[aid]["command"][field] != b[aid]["command"][field]:
                    return {"time_s": left["time_s"], "actor": aid, "field": field,
                            "original": a[aid]["command"][field], "replay": b[aid]["command"][field]}
    return None


def first_actor_divergence(original, replay, actor):
    for left, right in zip(original["trace"], replay["trace"]):
        a = (left.get("npc_execution") or {}).get(actor)
        b = (right.get("npc_execution") or {}).get(actor)
        if a is None or b is None:
            continue
        delta = b["actual_speed_mps"] - a["actual_speed_mps"]
        if abs(delta) > 1e-9:
            return {"time_s": left["time_s"], "actor": actor, "speed_delta_mps": delta,
                    "original_speed_mps": a["actual_speed_mps"], "replay_speed_mps": b["actual_speed_mps"]}
    return None


def first_ego_divergence(original, replay):
    for left, right in zip(original["trace"], replay["trace"]):
        delta = right.get("ego_speed_mps", 0.0) - left.get("ego_speed_mps", 0.0)
        if abs(delta) > 1e-9:
            return {"time_s": left["time_s"], "speed_delta_mps": delta}
    return None


def window(original, replay, start_s, end_s):
    a, b = index_by_time(original), index_by_time(replay)
    rows = []
    for time_s in sorted(a):
        if not start_s <= time_s <= end_s:
            continue
        left, right = a[time_s], b.get(time_s)
        if right is None:
            continue
        entry = {"time_s": time_s,
                 "ego_speed_mps": [left.get("ego_speed_mps"), right.get("ego_speed_mps")],
                 "ego_control": [left.get("ego_next_control"), right.get("ego_next_control")],
                 "actors": {}}
        for aid in ACTORS:
            ma = (left.get("npc_execution") or {}).get(aid)
            mb = (right.get("npc_execution") or {}).get(aid)
            if ma is None or mb is None:
                continue
            entry["actors"][aid] = {
                "speed_mps": [ma["actual_speed_mps"], mb["actual_speed_mps"]],
                "limited_speed_mps": [ma["limited_speed_mps"], mb["limited_speed_mps"]],
                "bumper_gap_m": [ma["guard_blocker"]["bumper_gap_m"] if ma["guard_blocker"] else None,
                                 mb["guard_blocker"]["bumper_gap_m"] if mb["guard_blocker"] else None],
                "command": [ma["command"], mb["command"]],
                "command_equal": ma["command"] == mb["command"]}
        rows.append(entry)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--original", required=True)
    parser.add_argument("--replay", required=True)
    parser.add_argument("--window", type=float, nargs=2, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    original, replay = load(args.original), load(args.replay)
    report = {
        "original_periodic_reference_time_s": original["periodic"]["reference_state"]["time_s"],
        "replay_periodic_reference_time_s": replay["periodic"]["reference_state"]["time_s"],
        "first_npc_command_divergence": first_npc_command_divergence(original, replay),
        "first_ego_divergence": first_ego_divergence(original, replay),
        "first_actor_divergence": [first_actor_divergence(original, replay, aid) for aid in ACTORS],
    }
    if args.window:
        report["window"] = window(original, replay, *args.window)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return
    print("参考时刻 original/replay:", report["original_periodic_reference_time_s"],
          report["replay_periodic_reference_time_s"])
    print("首个NPC命令分叉:", report["first_npc_command_divergence"])
    print("首个自车分叉:", report["first_ego_divergence"])
    for item in report["first_actor_divergence"]:
        print("首个车辆分叉:", item)
    for row in report.get("window", []):
        time_s = row["time_s"]
        ego = row["ego_speed_mps"]
        print(f"t={time_s:6.2f} ego {ego[0]:7.4f} vs {ego[1]:7.4f}")
        for aid, values in row["actors"].items():
            speeds = values["speed_mps"]
            print(f"    {aid:8s} speed {speeds[0]:7.4f} vs {speeds[1]:7.4f} "
                  f"limited {values['limited_speed_mps']} "
                  f"equal_command={values['command_equal']}")


if __name__ == "__main__":
    main()
