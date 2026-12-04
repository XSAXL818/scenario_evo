"""预热时长扫描（兜底参数化后）：warmup_s 独占时机控制。

trigger_deadline_s 设 60 s（等价于禁用兜底），插入车速度固定 6 m/s，
观察 warmup_s 与判定间距、碰撞与否的关系，定位碰撞窗口。
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

from scenario_evo.interaction import interaction_hash          # noqa: E402
from scenario_evo.suite_domain import validate_case            # noqa: E402
from scenario_evo.value import evaluate_result                 # noqa: E402

WARMUPS = (2.0, 3.0, 4.0, 5.0, 5.5, 6.0, 7.0)
NPC_SPEED = 6.0
TARGET_SPEED = 7.0
OUT = ROOT / "outputs" / "warmup_sweep2"
SOURCE = ROOT / "outputs" / "cutin_batch" / "cases" / "case_000001" / "scenario.json"


def build(warmup_s):
    case = json.loads(SOURCE.read_text(encoding="utf-8"))
    case["recipe"]["parameters"]["npc_speed"] = NPC_SPEED
    case["warmup_s"] = warmup_s
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["trigger_deadline_s"] = 60.0
    case["id"] = f"ws2_{warmup_s:g}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    if not SOURCE.is_file():
        raise SystemExit(f"模板缺失：{SOURCE}")
    rows = []
    for warmup_s in WARMUPS:
        case = build(warmup_s)
        case_path = OUT / "cases" / f"{case['id']}.json"
        case_path.parent.mkdir(parents=True, exist_ok=True)
        case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
        run_out = OUT / "runs" / case["id"]
        subprocess.run([PY, "-X", "utf8", "campaign.py", "online", "--case",
                        str(case_path.relative_to(ROOT)), "--out", str(run_out.relative_to(ROOT)),
                        "--mode", "rule", "--interval", "0.5", "--duration", "6",
                        "--task", "safety", "--start-mode", "stopped"],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
        result = run_out / "cases" / "online_case" / "result.json"
        row = {"warmup_s": warmup_s, "id": case["id"]}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            value = evaluate_result(data, case)
            motion = value.get("motion") or {}
            warm = data.get("warmup") or {}
            row.update({"collision": bool(data.get("collision_events")),
                        "verdict": value.get("verdict"),
                        "gap": value.get("gap_m"),
                        "ego_v": value.get("ego_speed_mps"),
                        "required": value.get("required_decel_mps2"),
                        "a_lat": motion.get("max_lateral_accel_mps2"),
                        "warm_end_clr": warm.get("end_clearance_m")})
            print(f"warmup={warmup_s:4.1f}s coll={str(row['collision']):5s} "
                  f"verdict={str(row['verdict']):20s} gap={str(row['gap']):8s} "
                  f"req={str(row['required']):8s} a_lat={str(row['a_lat']):7s} "
                  f"warm_clr={str(row['warm_end_clr'])[:6]}")
        else:
            row["verdict"] = "no_result"
            print(f"warmup={warmup_s:4.1f}s NO RESULT")
        rows.append(row)

    (OUT / "warmup_sweep2.json").write_text(
        json.dumps({"schema": "warmup-sweep-v2", "trigger_deadline_s": 60.0,
                    "npc_speed_mps": NPC_SPEED, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    print("\n预热 -> 判定间距（是否单调？）")
    for row in rows:
        print(f"  {row['warmup_s']:4.1f}s -> {row.get('gap')} m  {row.get('verdict')}")
    valuable = [row for row in rows if row.get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}: {[row['id'] for row in valuable]}")


if __name__ == "__main__":
    main()
