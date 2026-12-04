"""对照实验：仅纵向制动 vs 制动+侧向回避，重判全部归档运行。

用同一个 evaluate_result，只改 `lateral_clearance_m`：
- 2.0 m（默认）→ 允许侧向回避
- 1e6    → 侧向回避事实上不可行，等价于旧口径（只能刹车）
这样能干净地回答：新增的回避分支救回了多少场景、又是否改变了已有 valuable 的构成。
"""
import glob
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo import value as value_module  # noqa: E402

paths = sorted(set(glob.glob(str(ROOT / "outputs/**/cases/online_case/result.json"), recursive=True))
               | set(glob.glob(str(ROOT / "outputs/**/result.json"), recursive=True)))
print(f"待重判运行：{len(paths)}")


def load_case(path):
    probe = Path(path).parent
    for _ in range(4):
        if (probe / "scenario.json").is_file():
            return json.loads((probe / "scenario.json").read_text(encoding="utf-8"))
        probe = probe.parent
    parts = Path(path).parts
    cell = parts[-4] if len(parts) >= 4 else None
    probe = Path(path).parent
    for _ in range(5):
        if cell:
            for candidate in (probe / "cases" / f"{cell}.json",
                              probe.parent / "cases" / f"{cell}.json"):
                if candidate.is_file():
                    return json.loads(candidate.read_text(encoding="utf-8"))
        probe = probe.parent
    return {"dt": 0.05}


def judge_all(clearance):
    value_module.PHYSICAL_LIMITS["lateral_clearance_m"] = clearance
    out = {}
    for path in paths:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        case = load_case(path)
        identity = data.get("content_hash") or str(path)
        verdict = value_module.evaluate_result(data, case)
        # 同一案例只保留一次（重跑去重）
        out.setdefault(identity, verdict)
    return out


brake_only = judge_all(1e6)
with_steer = judge_all(2.0)

print(f"独立案例：{len(with_steer)}")
print("仅制动口径 :", dict(Counter(item.get("verdict") for item in brake_only.values())))
print("制动+转向 :", dict(Counter(item.get("verdict") for item in with_steer.values())))

rescued = [key for key, verdict in with_steer.items()
           if verdict.get("verdict") == "valuable"
           and (brake_only.get(key) or {}).get("verdict") != "valuable"]
lost = [key for key, verdict in brake_only.items()
        if verdict.get("verdict") == "valuable"
        and (with_steer.get(key) or {}).get("verdict") != "valuable"]

print(f"\n被转向分支救回（旧判不可解/无效 → 现 valuable）：{len(rescued)}")
print(f"被转向分支推翻（旧 valuable → 现非 valuable）：{len(lost)}（理论上应为 0）")

if rescued:
    print("\n救回的案例（示例前 8 个）：")
    for key in rescued[:8]:
        verdict = with_steer[key]
        avoidance = verdict.get("avoidance") or {}
        brake = avoidance.get("brake") or {}
        steer = avoidance.get("steer") or {}
        print(f"  {str(key)[:16]} solved_by={avoidance.get('solved_by')} "
              f"brake_req={brake.get('required_decel_mps2')} "
              f"steer_need={steer.get('time_needed_s')}s avail={steer.get('time_available_s')}s")

solved_by = Counter((item.get("avoidance") or {}).get("solved_by")
                    for item in with_steer.values()
                    if item.get("verdict") == "valuable")
print(f"\nvaluable 的回避方式分布：{dict(solved_by)}")

target = ROOT / "outputs" / "lateral_ablation.json"
target.write_text(json.dumps({
    "schema": "lateral-ablation-v1",
    "cases": len(with_steer),
    "brake_only": dict(Counter(item.get("verdict") for item in brake_only.values())),
    "with_steer": dict(Counter(item.get("verdict") for item in with_steer.values())),
    "rescued": len(rescued),
    "lost": len(lost),
    "valuable_solved_by": dict(solved_by),
}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n-> {target.relative_to(ROOT)}")
