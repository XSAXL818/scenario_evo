"""危险时刻扫描：trigger_at_s 控制危险何时开始，warmup_s 固定 5 s。

若 trigger_at_s 真是有效的时机旋钮，判定间距应随它单调下降，
并在某个时刻之后开始出现碰撞。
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

TIMES = (3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0)
WARMUP = 4.0
NPC_SPEED = 6.0
TARGET_SPEED = 7.0
OUT = ROOT / "outputs" / "trigger_at_sweep"
SOURCE = ROOT / "outputs" / "cutin_batch" / "cases" / "case_000001" / "scenario.json"


def build(trigger_at):
    case = json.loads(SOURCE.read_text(encoding="utf-8"))
    case["recipe"]["parameters"]["npc_speed"] = NPC_SPEED
    case["warmup_s"] = WARMUP
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["trigger_at_s"] = trigger_at
    case["id"] = f"ta_{trigger_at:g}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    if not SOURCE.is_file():
        raise SystemExit(f"模板缺失：{SOURCE}")
    rows = []
    for trigger_at in TIMES:
        case = build(trigger_at)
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
        row = {"trigger_at_s": trigger_at, "id": case["id"]}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            value = evaluate_result(data, case)
            motion = value.get("motion") or {}
            row.update({"collision": bool(data.get("collision_events")),
                        "verdict": value.get("verdict"),
                        "gap": value.get("gap_m"),
                        "ego_v": value.get("ego_speed_mps"),
                        "required": value.get("required_decel_mps2"),
                        "a_lat": motion.get("max_lateral_accel_mps2"),
                        "reasons": value.get("failure_reasons")})
            print(f"t_trig={trigger_at:4.1f}s coll={str(row['collision']):5s} "
                  f"verdict={str(row['verdict']):20s} gap={str(row['gap']):8s} "
                  f"v={str(row['ego_v']):7s} req={str(row['required']):8s} "
                  f"a_lat={str(row['a_lat']):7s} {row['reasons']}")
        else:
            row["verdict"] = "no_result"
            print(f"t_trig={trigger_at:4.1f}s NO RESULT")
        rows.append(row)

    (OUT / "trigger_at_sweep.json").write_text(
        json.dumps({"schema": "trigger-at-sweep-v1", "warmup_s": WARMUP,
                    "npc_speed_mps": NPC_SPEED, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    print("\n危险时刻 -> 判定间距：")
    for row in rows:
        print(f"  {row['trigger_at_s']:4.1f}s -> {row.get('gap')} m ({row.get('verdict')})")
    valuable = [row for row in rows if row.get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}: {[row['id'] for row in valuable]}")


if __name__ == "__main__":
    main()
