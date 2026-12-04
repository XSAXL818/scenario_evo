"""失败边界扫描：沿时距递减找主车失败点，并同时记录"是否仍然可解"。

有价值的测试场景 = 当前主车失败 ∧ 存在可行通过方式。若连物理极限内的制动都不足以避免，
那是无效测试（完美驾驶员也过不去）。因此每个判点同时报告：
  - 是否碰撞
  - 该状态所需的最小减速度（avoidability 的 required_deceleration_mps2）
  - 与物理极限（默认 8 m/s²）的比较

用法：
  python -X utf8 scripts/failure_boundary_sweep.py --out outputs/failure_boundary
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

from scenario_evo.interaction import interaction_hash          # noqa: E402
from scenario_evo.suite_domain import validate_case            # noqa: E402
from scenario_evo.value import headway_s                       # noqa: E402

# 时距阶梯：自车 12 m/s、前车 4 m/s，闭合速度 8 m/s。
# headway_s 是"若不减速，多久撞上"，直接决定所需减速度。
# 有价值带：required = v^2/(2d) 需 <= 8 m/s^2 且尽量接近它。
# v=14 m/s 时 d 需 >= 12.25 m；取 12.5/15/18/22 对应 7.84/6.53/5.44/4.45 m/s^2。
LADDER = (
    ("b_7p8", 12.5),
    ("b_6p5", 15.0),
    ("b_5p4", 18.0),
    ("b_4p5", 22.0),
)
EGO_SPEED = 14.0
LEAD_SPEED = EGO_SPEED  # 等速：慢车会让主车提前减速，危险被提前告知
PHYSICAL_LIMIT = 8.0


def build(source, distance, name):
    case = json.loads(source.read_text(encoding="utf-8"))
    # lead_brake is a single-NPC family, so it has no merge constraint coupling the lead distance
    # to a lateral actor. That is what makes an infeasible time headway reachable at all.
    params = case["recipe"]["parameters"]
    params.update({
        "distance": distance,
        "trigger_distance": distance,
        "npc_speed": LEAD_SPEED,
        "brake": 0.9,
    })
    # distance only reaches the simulator through npc_spawn, which is frozen at compile time.
    # Patching the recipe alone silently keeps the original spawn: validation passes and every
    # ladder point reuses the same lead position. Rebuild the spawn from the case's own route
    # (points are about 1 m apart) so the parameter actually moves the lead.
    route = case.get("route") or []
    if not route:
        raise ValueError("case has no route, cannot place the lead by distance")
    index = max(1, min(len(route) - 1, int(round(distance))))
    spawn = json.loads(json.dumps(route[index]))
    spawn["z"] = float(spawn.get("z", 0.5)) + 0.5
    case["npc_spawn"] = spawn

    case["initial_speed"] = {"ego": EGO_SPEED, "npc": LEAD_SPEED}
    case["id"] = f"boundary_{name}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="一个已编译案例，用作模板")
    parser.add_argument("--out", default="outputs/failure_boundary")
    args = parser.parse_args()
    source = ROOT / args.source
    out_root = ROOT / args.out
    rows = []
    for name, distance in LADDER:
        case = build(source, distance, name)
        case_path = out_root / "cases" / f"{name}.json"
        case_path.parent.mkdir(parents=True, exist_ok=True)
        case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
        run_out = out_root / "runs" / name
        proc = subprocess.run([PY, "-X", "utf8", "campaign.py", "online",
                               "--case", str(case_path.relative_to(ROOT)), "--out",
                               str(run_out.relative_to(ROOT)), "--mode", "rule",
                               "--interval", "0.5", "--duration", "6", "--task", "safety",
                               "--start-mode", "stopped"],
                              cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        result_path = run_out / "cases" / "online_case" / "result.json"
        row = {"label": name, "distance_m": distance,
               "headway_s": headway_s(distance, EGO_SPEED, LEAD_SPEED),
               "exit": proc.returncode, "collision": None, "severity": None,
               "required_decel_mps2": None, "feasible": None}
        if result_path.is_file():
            data = json.loads(result_path.read_text(encoding="utf-8"))
            evaluation = data.get("failure_evaluation") or {}
            avoid = data.get("avoidability") or {}
            row["collision"] = evaluation.get("severity") == "collision"
            row["severity"] = evaluation.get("severity")
            required = avoid.get("required_deceleration_mps2")
            row["required_decel_mps2"] = required
            row["feasible"] = (None if not isinstance(required, (int, float))
                               else required <= PHYSICAL_LIMIT)
        else:
            row["note"] = (proc.stdout or proc.stderr or "")[-200:].replace("\n", " ")
        rows.append(row)
        print(f"{name:7s} d={distance:5.1f}m T={row['headway_s']:4.2f}s "
              f"collision={row['collision']} severity={row['severity']} "
              f"req_decel={row['required_decel_mps2']} feasible={row['feasible']}"
              + (f"  [{row.get('note','')}]" if row.get('note') else ""))
    summary = {"schema": "failure-boundary-sweep-v1", "ego_speed_mps": EGO_SPEED,
               "lead_speed_mps": LEAD_SPEED, "physical_limit_mps2": PHYSICAL_LIMIT,
               "collisions": sum(1 for row in rows if row["collision"]),
               "valuable": sum(1 for row in rows
                               if row["collision"] and row["feasible"] is not False),
               "rows": rows}
    target = ROOT / args.out / "sweep.json"
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n碰撞 {summary['collisions']}/{len(rows)}；"
          f"其中仍可解（有价值）{summary['valuable']} 例 -> {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
