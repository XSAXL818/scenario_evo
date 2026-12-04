"""跨族复验：在归档运行上重算 value 判定，检查判据在非 cut_in 族上的行为。

不改仿真、不花 CARLA 时间：value 判定只依赖 result.json（trace + 事件），
因此可以对历史运行离线重算。目的是检验判据是否只在 cut_in 一族上有效，
以及在别的族上是否会给出不合理判定（例如把正常运行判成失败）。
"""
import glob
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.value import evaluate_result  # noqa: E402

paths = [path for path in glob.glob(str(ROOT / "outputs/**/result.json"), recursive=True)]
print(f"归档 result.json：{len(paths)} 个")

by_family = defaultdict(lambda: {"total": 0, "verdicts": Counter(),
                                 "collisions": 0, "reasons": Counter(),
                                 "examples": []})
unresolved = 0
for path in paths:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        unresolved += 1
        continue
    # 族名来自 result 里记录的 recipe 或 case_id；缺了就跳过
    family = None
    for key in ("family", "recipe_family"):
        value = data.get(key)
        if isinstance(value, str):
            family = value
            break
    if family is None:
        recipe = data.get("recipe") or {}
        if isinstance(recipe, dict) and isinstance(recipe.get("family"), str):
            family = recipe["family"]
    if family is None:
        # Most archived results do not record the family; the sibling scenario.json does.
        sibling = Path(path).parent / "scenario.json"
        if sibling.is_file():
            try:
                recipe = json.loads(sibling.read_text(encoding="utf-8")).get("recipe") or {}
                if isinstance(recipe.get("family"), str):
                    family = recipe["family"]
            except (OSError, json.JSONDecodeError):
                pass
    if family is None:
        family = "unknown"
    verdict = evaluate_result(data, {"dt": data.get("dt", 0.05)})
    bucket = by_family[family]
    bucket["total"] += 1
    bucket["verdicts"][verdict.get("verdict")] += 1
    if data.get("collision_events"):
        bucket["collisions"] += 1
    for reason in verdict.get("failure_reasons") or []:
        bucket["reasons"][reason] += 1
    if len(bucket["examples"]) < 2:
        bucket["examples"].append({"path": str(Path(path).relative_to(ROOT)),
                                   "verdict": verdict.get("verdict"),
                                   "why": verdict.get("why")})

print()
for family, bucket in sorted(by_family.items(), key=lambda item: -item[1]["total"]):
    print(f"== {family}: {bucket['total']} 次运行，碰撞 {bucket['collisions']}")
    print(f"   verdict 分布: {dict(bucket['verdicts'])}")
    if bucket["reasons"]:
        print(f"   失败原因: {dict(bucket['reasons'])}")
    for example in bucket["examples"]:
        print(f"   例: {example['path']} -> {example['verdict']} ({example['why']})")

report = {"schema": "cross-family-value-v1", "runs": len(paths) - unresolved,
          "families": {family: {"total": bucket["total"],
                                "collisions": bucket["collisions"],
                                "verdicts": dict(bucket["verdicts"]),
                                "reasons": dict(bucket["reasons"]),
                                "examples": bucket["examples"]}
                       for family, bucket in by_family.items()}}
target = ROOT / "outputs" / "cross_family_value.json"
target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n-> {target.relative_to(ROOT)}")
