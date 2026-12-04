"""口径切换回归：用真值口径重跑已知 valuable 场景，检查判定是否翻转。

物理自洽口径已从「npc_lateral_m 二阶差分」改为「仿真真值加速度分量」。
单例对比一致（0.972 vs 0.942），但必须对全部已知 valuable 做回归——
若口径切换让判定翻转，此前关于「7 个 valuable」的结论就要重算。
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

from scenario_evo.value import evaluate_result  # noqa: E402

OUT = ROOT / "outputs" / "regression_gt"
CASES = [
    ("cutin_map", "map_g3_v6"),
    ("cutin_map", "map_g4_v6"),
    ("cutin_map", "map_g5_v6"),
    ("cutin_map", "map_g6_v6"),
    ("cutin_brake", "cb_g12_v6"),
    ("cutin_brake", "cb_g18_v6"),
    ("cutin_brake", "cb_g25_v6"),
]


def main():
    rows = []
    for dataset, cell in CASES:
        case_path = ROOT / f"outputs/{dataset}/cases/{cell}.json"
        if not case_path.is_file():
            print(f"{cell:14s} SKIP (no case file)")
            continue
        case = json.loads(case_path.read_text(encoding="utf-8"))
        old_path = ROOT / f"outputs/{dataset}/runs/{cell}/cases/online_case/result.json"
        old_verdict = None
        if old_path.is_file():
            old_verdict = (json.loads(old_path.read_text(encoding="utf-8")).get("value") or {}).get("verdict")

        run_out = OUT / cell
        subprocess.run([PY, "-X", "utf8", "campaign.py", "online", "--case",
                        str(case_path.relative_to(ROOT)), "--out",
                        str(run_out.relative_to(ROOT)), "--mode", "rule",
                        "--interval", "0.5", "--duration", "6", "--task", "safety",
                        "--start-mode", "stopped"],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
        result = run_out / "cases" / "online_case" / "result.json"
        row = {"cell": cell, "dataset": dataset, "old_verdict": old_verdict}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            value = evaluate_result(data, case)
            motion = value.get("motion") or {}
            row.update({"new_verdict": value.get("verdict"),
                        "collision": bool(data.get("collision_events")),
                        "source": motion.get("source"),
                        "a_lat": motion.get("max_lateral_accel_mps2"),
                        "a_lat_raw": motion.get("max_lateral_accel_raw_mps2"),
                        "gap": value.get("gap_m"),
                        "required": value.get("required_decod_mps2") if False
                        else value.get("required_decel_mps2")})
            same = (old_verdict == row["new_verdict"])
            print(f"{cell:14s} old={str(old_verdict):20s} new={str(row['new_verdict']):20s} "
                  f"{'same' if same else 'CHANGED':7s} a_lat={row['a_lat']} "
                  f"source={row['source']}")
        else:
            row["new_verdict"] = "no_result"
            print(f"{cell:14s} NO RESULT")
        rows.append(row)

    (OUT / "regression.json").write_text(
        json.dumps({"schema": "gt-regression-v1", "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    changed = [row for row in rows if row.get("old_verdict") != row.get("new_verdict")]
    print(f"\n{len(rows)} 例，翻转 {len(changed)} 例：{[row['cell'] for row in changed]}")
    print(f"新口径 valuable {sum(1 for row in rows if row.get('new_verdict') == 'valuable')}/{len(rows)}")


if __name__ == "__main__":
    main()
