"""用生成器自身采样取案例（spawn 由编译期校验），加预热段后跑，输出 value 判定。

不手写 npc_spawn：L42.2 证明按 route 索引手写会落到被占用的位置，前车出生即碰撞。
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

WARMUP_S = 8.0
BRAKE = 0.9
TARGET_CRUISE_MPS = 12.0
OUT = ROOT / "outputs" / "warmup_probe"
COLLECTION = ROOT / "outputs" / "lead_brake_batch"


def generate(count, seed):
    proc = subprocess.run([PY, "-X", "utf8", "campaign.py", "generate", "--compile-only",
                           "--count", str(count), "--families", "lead_brake",
                           "--seed", str(seed), "--out", str(COLLECTION)],
                          cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    print("generate:", (proc.stdout or proc.stderr).strip().splitlines()[-1][:110])
    return sorted(COLLECTION.glob("cases/*/scenario.json"))


def prepare(source):
    """Return (case, distance) with warm-up added, or (None, distance) when out of band."""
    case = json.loads(source.read_text(encoding="utf-8"))
    params = case["recipe"]["parameters"]
    distance = float(params["distance"])
    if not 12.3 <= distance <= 31.5:
        return None, distance
    case["warmup_s"] = WARMUP_S
    case["warmup_target_speed_mps"] = TARGET_CRUISE_MPS
    params["brake"] = BRAKE
    params["trigger_distance"] = distance
    case["initial_speed"] = {}
    case["id"] = f"warmup_{source.parent.name}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case, distance


def main():
    cases = generate(8, 907)
    print(f"generated {len(cases)} cases")
    picked = []
    for source in cases:
        case, distance = prepare(source)
        if case is None:
            print(f"  skip {source.parent.name}: distance {distance:.1f} m 不在有价值带内")
            continue
        target = OUT / "cases" / f"{case['id']}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
        picked.append((target, case["id"], distance))
    print(f"picked {len(picked)} cases in the band 12.3-31.5 m")

    rows = []
    for target, case_id, distance in picked:
        run_out = OUT / "runs" / case_id
        proc = subprocess.run([PY, "-X", "utf8", "campaign.py", "online", "--case",
                               str(target.relative_to(ROOT)), "--out",
                               str(run_out.relative_to(ROOT)), "--mode", "rule",
                               "--interval", "0.5", "--duration", "6", "--task", "safety",
                               "--start-mode", "stopped"],
                              cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        result = run_out / "cases" / "online_case" / "result.json"
        row = {"id": case_id, "distance_m": distance, "exit": proc.returncode}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            row.update({"value": data.get("value"), "termination": data.get("termination"),
                        "rows": len(data.get("trace") or [])})
            verdict = (data.get("value") or {}).get("verdict")
            print(f"{case_id:26s} d={distance:5.1f}m rows={row['rows']:4d} verdict={verdict}")
        else:
            row["note"] = (proc.stdout or proc.stderr or "")[-160:].replace("\n", " ")
            print(f"{case_id:26s} d={distance:5.1f}m FAILED {row['note'][:80]}")
        rows.append(row)

    (OUT / "warmup_probe.json").write_text(
        json.dumps({"schema": "warmup-probe-v1", "warmup_s": WARMUP_S, "brake": BRAKE,
                    "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    valuable = [row for row in rows if (row.get("value") or {}).get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}")


if __name__ == "__main__":
    main()
