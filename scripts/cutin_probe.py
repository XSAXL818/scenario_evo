"""横向突然插入探测：插入间隙是主控参数。

第 6 轮结论（L45.2）：纵向急刹在 7.5 m/s 限速 + 保守跟车下不可能碰撞，
主车总能停在 3.5–6 m 外。真实能产生碰撞的危险源是横向突然插入——插入车在
数米内进入本车道，间隙小于主车制动距离。

`cut_in` 族在触发后把前车目标航点设为自车位置（横向插入），
而触发条件 `longitudinal <= trigger_distance` 使 **trigger_distance 即插入间隙**。

本脚本沿插入间隙扫一遍，记录碰撞与 value 判定。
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

WARMUP_S = 5.0
TARGET_SPEED = 7.0          # 第 6 轮实测主车峰值约 7.2-7.5 m/s（地图限速）
GAPS = (3.0, 4.0, 5.0, 6.0, 8.0)
OUT = ROOT / "outputs" / "cutin_probe"
COLLECTION = ROOT / "outputs" / "cutin_batch"


def generate(count, seed):
    proc = subprocess.run([PY, "-X", "utf8", "campaign.py", "generate", "--compile-only",
                           "--count", str(count), "--families", "cut_in", "--seed", str(seed),
                           "--out", str(COLLECTION)], cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    print("generate:", (proc.stdout or proc.stderr).strip().splitlines()[-1][:100])
    return sorted(COLLECTION.glob("cases/*/scenario.json"))


def build(source, gap):
    case = json.loads(source.read_text(encoding="utf-8"))
    params = case["recipe"]["parameters"]
    params["trigger_distance"] = gap            # = 插入间隙
    params["npc_speed"] = min(float(params["npc_speed"]), TARGET_SPEED)
    case["warmup_s"] = WARMUP_S
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["id"] = f"cutin_g{gap:g}_{source.parent.name}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    cases = generate(4, 1207)
    print(f"generated {len(cases)} cut_in cases")
    if not cases:
        raise SystemExit("no cut_in cases compiled")
    source = cases[0]
    template = json.loads(source.read_text(encoding="utf-8"))
    print("template params:", template["recipe"]["parameters"])

    rows = []
    for gap in GAPS:
        case = build(source, gap)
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
        row = {"gap_m": gap, "id": case["id"]}
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            value = data.get("value") or {}
            term = data.get("termination") or {}
            warm = data.get("warmup") or {}
            trace = data.get("trace") or []
            clears = [r.get("clearance_proxy_m") for r in trace
                      if isinstance(r.get("clearance_proxy_m"), (int, float))]
            row.update({"verdict": value.get("verdict"), "reasons": value.get("failure_reasons"),
                        "collisions": len(data.get("collision_events") or []),
                        "required": value.get("required_decel_mps2"),
                        "ego_v": value.get("ego_speed_mps"), "gap_at_onset": value.get("gap_m"),
                        "warm_end_v": warm.get("end_speed_mps"),
                        "min_clearance": round(min(clears), 2) if clears else None,
                        "stop_reason": term.get("stop_reason")})
            print(f"gap={gap:4.1f}m  verdict={row['verdict']:22s} collisions={row['collisions']} "
                  f"min_clr={row['min_clearance']} warm_v={row['warm_end_v']} "
                  f"req={row['required']} reasons={row['reasons']}")
        else:
            row["note"] = "no result"
            print(f"gap={gap:4.1f}m  NO RESULT")
        rows.append(row)

    (OUT / "cutin_probe.json").write_text(
        json.dumps({"schema": "cutin-probe-v1", "warmup_s": WARMUP_S,
                    "target_speed_mps": TARGET_SPEED, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    collisions = [row for row in rows if row.get("collisions")]
    valuable = [row for row in rows if row.get("verdict") == "valuable"]
    print(f"\n碰撞 {len(collisions)}/{len(rows)}；valuable {len(valuable)}/{len(rows)}")


if __name__ == "__main__":
    main()
