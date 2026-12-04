"""并线完成后急刹：二维小扫（间隙 × 插入车速度），post_entry_brake 固定 0.8。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

from scenario_evo.interaction import interaction_hash          # noqa: E402
from scenario_evo.suite_domain import validate_case            # noqa: E402
from scenario_evo.value import evaluate_result, motion_consistency  # noqa: E402

WARMUP_S = 5.0
TARGET_SPEED = 7.0
POST_BRAKE = 0.9
GAPS = (12.0, 18.0, 25.0)
SPEEDS = (6.0,)
OUT = ROOT / "outputs" / "cutin_brake"
SOURCE = ROOT / "outputs" / "cutin_batch" / "cases" / "case_000001" / "scenario.json"


def build(gap, npc_speed):
    case = json.loads(SOURCE.read_text(encoding="utf-8"))
    params = case["recipe"]["parameters"]
    params["trigger_distance"] = gap
    params["npc_speed"] = npc_speed
    case["warmup_s"] = WARMUP_S
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["post_entry_brake"] = POST_BRAKE
    case["id"] = f"cb_g{gap:g}_v{npc_speed:g}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    if not SOURCE.is_file():
        raise SystemExit(f"模板缺失：{SOURCE}")
    rows = []
    for gap in GAPS:
        for npc_speed in SPEEDS:
            case = build(gap, npc_speed)
            case_path = OUT / "cases" / f"{case['id']}.json"
            case_path.parent.mkdir(parents=True, exist_ok=True)
            case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
            run_out = OUT / "runs" / case["id"]
            subprocess.run([PY, "-X", "utf8", "campaign.py", "online", "--case",
                            str(case_path.relative_to(ROOT)), "--out",
                            str(run_out.relative_to(ROOT)), "--mode", "rule",
                            "--interval", "0.5", "--duration", "6", "--task", "safety",
                            "--start-mode", "stopped"],
                           cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
            result = run_out / "cases" / "online_case" / "result.json"
            row = {"gap_m": gap, "npc_speed_mps": npc_speed, "id": case["id"]}
            if result.is_file():
                data = json.loads(result.read_text(encoding="utf-8"))
                value = evaluate_result(data, case)
                motion = motion_consistency(data.get("trace") or [])
                row.update({"collision": bool(data.get("collision_events")),
                            "verdict": value.get("verdict"),
                            "reasons": value.get("failure_reasons"),
                            "phys": motion.get("consistent"),
                            "a_lat": motion.get("max_lateral_accel_mps2"),
                            "frames": motion.get("frames"),
                            "final_lat": motion.get("final_lateral_m"),
                            "required": value.get("required_decel_mps2")})
            else:
                row["verdict"] = "no_result"
            rows.append(row)
            print(f"gap={gap:4.1f} v={npc_speed:3.1f}  coll={str(row.get('collision')):5s} "
                  f"verdict={str(row.get('verdict')):20s} phys={row.get('phys')} "
                  f"a_lat={row.get('a_lat')} frames={row.get('frames')} "
                  f"final_lat={row.get('final_lat')} req={row.get('required')}")

    (OUT / "cutin_brake.json").write_text(
        json.dumps({"schema": "cutin-brake-v1", "post_entry_brake": POST_BRAKE,
                    "warmup_s": WARMUP_S, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    valuable = [row for row in rows if row.get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}: {[row['id'] for row in valuable]}")


if __name__ == "__main__":
    main()
