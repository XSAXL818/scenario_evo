"""二维扫描：插入间隙 × 插入车速度（横向速率代理）→ 碰撞 / 价值 / 物理自洽。

第 8 轮结论（L47.2）：碰撞与否同时取决于插入持续时间，而该时长此前完全未受控。
CARLA 的并线控制器横向速率随车速升高，因此 `npc_speed` 是可控的横移速率代理；
真实插入时长仍从 trace 的 npc_lateral_m 时序实测，作为报告字段而非假设。

输出一张矩阵，标出每个格子的：
  collision? / verdict / a_lat 峰值 / 实测插入时长 / required 减速度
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
from scenario_evo.value import evaluate_result, motion_consistency  # noqa: E402

WARMUP_S = 5.0
TARGET_SPEED = 7.0
GAPS = (3.0, 4.0, 5.0, 6.0)
SPEEDS = (4.0, 6.0, 8.0, 10.0)
OUT = ROOT / "outputs" / "cutin_map"
SOURCE = ROOT / "outputs" / "cutin_batch" / "cases" / "case_000001" / "scenario.json"


def insertion_duration(trace, dt=0.05, threshold=0.25):
    """Time from first significant lateral change until it settles again."""
    series = [(row.get("time_s") or 0.0, row.get("npc_lateral_m"))
              for row in trace if isinstance(row.get("npc_lateral_m"), (int, float))]
    if len(series) < 5:
        return None
    start_index = None
    for index in range(1, len(series)):
        if abs(series[index][1] - series[index - 1][1]) > threshold * dt * 4:
            start_index = index - 1
            break
    if start_index is None:
        return None
    settled = None
    moving = True
    for index in range(start_index + 1, len(series)):
        if abs(series[index][1] - series[index - 1][1]) > threshold * dt:
            moving = True
        elif moving:
            moving = False
            settled = series[index][0]
            break
    if settled is None:
        return None
    return round(settled - series[start_index][0], 2)


def build(source, gap, npc_speed):
    case = json.loads(source.read_text(encoding="utf-8"))
    params = case["recipe"]["parameters"]
    params["trigger_distance"] = gap
    params["npc_speed"] = npc_speed
    case["warmup_s"] = WARMUP_S
    case["warmup_target_speed_mps"] = TARGET_SPEED
    case["id"] = f"map_g{gap:g}_v{npc_speed:g}"
    case.pop("content_hash", None)
    case["content_hash"] = interaction_hash(case)
    validate_case(case)
    return case


def main():
    if not SOURCE.is_file():
        raise SystemExit(f"模板缺失：{SOURCE}（先跑 scripts/cutin_probe.py 生成）")
    rows = []
    for gap in GAPS:
        for npc_speed in SPEEDS:
            case = build(SOURCE, gap, npc_speed)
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
                row.update({
                    "collision": len(data.get("collision_events") or []) > 0,
                    "verdict": value.get("verdict"),
                    "a_lat": motion.get("max_lateral_accel_mps2"),
                    "insert_s": insertion_duration(data.get("trace") or []),
                    "required": value.get("required_decel_mps2"),
                    "ego_v": value.get("ego_speed_mps"),
                })
            else:
                row["error"] = "no result"
            rows.append(row)
            print(f"gap={gap:4.1f} v={npc_speed:4.1f}  collision={str(row.get('collision')):5s} "
                  f"verdict={str(row.get('verdict')):20s} a_lat={row.get('a_lat')} "
                  f"insert={row.get('insert_s')}s req={row.get('required')}")

    (OUT / "cutin_map.json").write_text(
        json.dumps({"schema": "cutin-map-v1", "warmup_s": WARMUP_S,
                    "target_speed_mps": TARGET_SPEED, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n矩阵（行=间隙，列=插入车速度）：")
    print("        " + "".join(f"{speed:>12.0f}" for speed in SPEEDS))
    for gap in GAPS:
        cells = []
        for speed in SPEEDS:
            match = next((item for item in rows
                          if item["gap_m"] == gap and item["npc_speed_mps"] == speed), {})
            verdict = match.get("verdict") or "?"
            mark = {"valuable": "★", "invalid_unphysical": "×",
                    "invalid_unavoidable": "!",
                    "not_a_failure": "."}.get(verdict, "?")
            cells.append(f"{mark:>12s}")
        print(f"  {gap:4.1f}  " + "".join(cells))
    valuable = [item for item in rows if item.get("verdict") == "valuable"]
    print(f"\nvaluable {len(valuable)}/{len(rows)}")


if __name__ == "__main__":
    main()
