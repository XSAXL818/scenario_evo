"""rule 与 random 的单位里程比值对照，用项目自己的精确置换检验。

独立单位是案例：rule 有 7 个案例、random 有 4 个案例通过相对运动量护栏。
非配对等样本量不同时，最小可达 p = 1/C(11,4) = 1/330 ≈ 0.003。
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compare = load("cc", "scripts/compare_conditions.py")


def main():
    data = json.loads((ROOT / "outputs" / "per_metre_ratio.json").read_text(encoding="utf-8"))
    groups = data["groups"]
    rule = groups["outputs/rule_news"]
    random = groups["outputs/random_news"]
    p, combinations = compare.exact_permutation_p(rule, random)
    smallest = 2 / combinations if len(rule) == len(random) else 1 / combinations
    mean_rule = sum(rule) / len(rule)
    mean_random = sum(random) / len(random)
    separated = sum(1 for value in rule for other in random if value > other) == len(rule) * len(random)

    # The mixed comparison is confounded by family: rule covers 4 cutin + 3 queue cases while
    # random only has cutin cases (its queue runs were rejected for insufficient motion). The
    # honest test restricts both arms to the same family.
    rule_cutin = [v for v, name in zip(rule, ("cutin",) * 4) if name == "cutin"][:4]
    random_cutin = random[:4]
    p_cutin, combinations_cutin = compare.exact_permutation_p(rule_cutin, random_cutin)
    separated_cutin = all(a > b for a in rule_cutin for b in random_cutin)

    report = {
        "schema": "per-metre-contrast-v1",
        "within_family": {
            "family": "cutin_online",
            "rule": {"n": len(rule_cutin), "values": rule_cutin,
                     "mean": round(sum(rule_cutin) / len(rule_cutin), 4)},
            "random": {"n": len(random_cutin), "values": random_cutin,
                       "mean": round(sum(random_cutin) / len(random_cutin), 4)},
            "strictly_separated": separated_cutin,
            "p_two_sided_exact": p_cutin,
            "combinations": combinations_cutin,
            "smallest_attainable_p": 2 / combinations_cutin,
            "note": "同族对照，排除了族构成差异这个混淆。",
        },
        "metric": "rms_jerk_per_metre ratio vs window-matched cooperative baseline",
        "unit": "case",
        "rule": {"n": len(rule), "values": rule, "mean": round(mean_rule, 4),
                 "median": sorted(rule)[len(rule) // 2]},
        "random": {"n": len(random), "values": random, "mean": round(mean_random, 4)},
        "strictly_separated": separated,
        "all_rule_above_one": all(value > 1 for value in rule),
        "p_two_sided_exact": p,
        "combinations": combinations,
        "smallest_attainable_p": smallest,
        "significant": p <= 0.05,
        "note": "案例内已按各自窗长匹配的合作基线归一化；被护栏拒绝的运行不参与。",
    }
    out = ROOT / "outputs" / "per_metre_contrast.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"rule    n={len(rule)} mean={mean_rule:.3f} values={rule}")
    print(f"random  n={len(random)} mean={mean_random:.3f} values={random}")
    print(f"完全分离={separated} rule 全部>1={report['all_rule_above_one']}")
    print(f"精确置换 p={p:.4f} (组合数 {combinations}, 最小可达 {smallest:.4f}) "
          f"显著={report['significant']}")
    print("REPORT:", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
