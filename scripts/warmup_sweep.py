"""预热时长扫描：验证 warmup_s 才是控制判定时刻间距的量（第 11 轮 L50.4 的推论）。

固定其余参数（模板的 trigger_distance、npc_speed 6 m/s），只改 warmup_s，
观察判定时刻的间距、碰撞与否与 verdict 如何随之变化。
若 warmup_s 真是主控量，判定间距应随它单调变化。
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

WARMUPS = (2.0, 3.0, 4.0, 5.0, 6.0, 8.0)
NPC_SPEED = 6.0
TARGET_SPEED = 7.0
OUT = ROOT / "outputs" / "warmup_sweep"
SOURCE = ROOT / "outputs" / "cutin_batch" / "cases" / "case_000001" / "scenario.json"


def build(warmup_s):
    case = json.loads(SOURCE.read_text(encoding="utf-8"))
    case["recipe"]["parameters"]["npc_speed"] = NPC_SPEED
    case["warmup_s"] = warmup_s
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["id"] = f"ws_{warmup_s:g}"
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
                        "warm_end_v": warm.get("end_speed_mps"),
                        "warm_end_clear": warm.get("end_clearance_m")})
            print(f"warmup={warmup_s:3.1f}s coll={str(row['collision']):5s} "
                  f"verdict={str(row['verdict']):20s} gap={row['gap']} "
                  f"ego_v={row['ego_v']} req={row['required']} "
                  f"warm_end_v={row['warm_end_v']} warm_end_clr={row['warm_end_clear']}")
        else:
            row["verdict"] = "no_result"
            print(f"warmup={warmup_s:3.1f}s NO RESULT")
        rows.append(row)

    (OUT / "warmup_sweep.json").write_text(
        json.dumps({"schema": "warmup-sweep-v1", "npc_speed_mps": NPC_SPEED,
                    "target_speed_mps": TARGET_SPEED, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n预热时长 -> 判定间距：")
    for row in rows:
        gap = row.get("gap")
        print(f"  {row['warmup_s']:4.1f}s -> {gap if gap is not None else '—'} m "
              f"({row.get('verdict')})")
    valuable = [row for row in rows if row.get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}: {[row['id'] for row in valuable]}")


if __name__ == "__main__":
    main()
