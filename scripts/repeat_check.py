"""可复现性检查：同一 case 连续跑 N 次，比较判定结果。

第 12 轮发现「同名义配置在本轮判 invalid_unphysical、在第 10 轮判 valuable」。
如果同一配置自身就不稳定，那么任何难度梯度都无从谈起，因此先验证这一点。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

from scenario_evo.value import evaluate_result, motion_consistency  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--out", default="outputs/repeat_check")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()

    case_path = ROOT / args.case
    case = json.loads(case_path.read_text(encoding="utf-8"))
    print(f"case: {args.case}")
    print(f"  family={case['recipe']['family']} params={case['recipe']['parameters']}")
    print(f"  warmup_s={case.get('warmup_s')} post_entry_brake={case.get('post_entry_brake')}")
    print(f"  content_hash={case.get('content_hash', '')[:16]}")

    rows = []
    for index in range(args.repeats):
        run_out = ROOT / args.out / f"run_{index:02d}"
        subprocess.run([PY, "-X", "utf8", "campaign.py", "online", "--case", args.case,
                        "--out", str(run_out.relative_to(ROOT)), "--mode", "rule",
                        "--interval", "0.5", "--duration", "6", "--task", "safety",
                        "--start-mode", "stopped"],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
        result = run_out / "cases" / "online_case" / "result.json"
        row = {"run": index}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            value = evaluate_result(data, case)
            # Use the verdicts own (contact-truncated) motion block, not the raw trace: the raw
            # series still contains the contact impulse and would report a misleading peak.
            motion = value.get("motion") or {}
            row.update({"verdict": value.get("verdict"),
                        "collision": bool(data.get("collision_events")),
                        "collision_at": data.get("collision_time_s"),
                        "gap": value.get("gap_m"),
                        "ego_v": value.get("ego_speed_mps"),
                        "required": value.get("required_decel_mps2"),
                        "a_lat": motion.get("max_lateral_accel_mps2"),
                        "a_lat_raw": motion.get("max_lateral_accel_raw_mps2"),
                        "frames": len(data.get("trace") or [])})
        else:
            row["verdict"] = "no_result"
        rows.append(row)
        print(f"  run {index}: verdict={row.get('verdict')} collision={row.get('collision')} "
              f"t_coll={row.get('collision_at')} gap={row.get('gap')} "
              f"req={row.get('required')} a_lat={row.get('a_lat')} frames={row.get('frames')}")

    verdicts = {row.get("verdict") for row in rows}
    collisions = {bool(row.get("collision")) for row in rows}
    gaps = [row.get("gap") for row in rows if isinstance(row.get("gap"), (int, float))]
    summary = {
        "schema": "repeat-check-v1",
        "case": args.case,
        "repeats": args.repeats,
        "verdicts": sorted(str(item) for item in verdicts),
        "stable_verdict": len(verdicts) == 1,
        "stable_collision": len(collisions) == 1,
        "gap_spread_m": (round(max(gaps) - min(gaps), 3) if len(gaps) > 1 else 0.0),
        "rows": rows,
    }
    target = ROOT / args.out / "repeat_check.json"
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nverdicts={summary['verdicts']} stable={summary['stable_verdict']} "
          f"collision_stable={summary['stable_collision']} "
          f"gap_spread={summary['gap_spread_m']} m")
    print(f"-> {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
