"""案例级条件对比：两个条件各自的相对退化，按案例配对做符号翻转。

用法：
  python -X utf8 scripts/case_level_compare.py \
      --a outputs/relative_degradation_news.json --a-label rule \
      --b outputs/relative_degradation_random.json --b-label random \
      --metric jerk_exposure_fraction --out outputs/case_level_rule_vs_random.json

独立单位是案例。每个案例先用它的合作基线算 Δ，再对同一案例的两个条件做配对符号翻转，
这样 p 反映的是"条件差异在案例间是否一致"，而不是运行重复数。
"""
import argparse
import json
from pathlib import Path


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {record["case_id"]: record for record in data["records"]}


def signflip(differences):
    """Exact two-sided paired sign-flip test; returns (p, combinations)."""
    n = len(differences)
    observed = abs(sum(differences))
    total = 0
    hits = 0
    for mask in range(1 << n):
        flipped = sum(value if (mask >> i) & 1 else -value for i, value in enumerate(differences))
        total += 1
        if abs(flipped) >= observed - 1e-12:
            hits += 1
    return hits / total, total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True)
    parser.add_argument("--a-label", default="a")
    parser.add_argument("--b", required=True)
    parser.add_argument("--b-label", default="b")
    parser.add_argument("--metric", default="jerk_exposure_fraction")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--min-progress", dest="min_progress", type=float, default=5.0,
                        help="两臂自车进度都须超过此值，否则该案例不能用于条件对比")
    parser.add_argument("--keep-all", dest="min_progress", action="store_const", const=0.0,
                        help="关闭运动量护栏（仅供诊断，不用于结论）")
    args = parser.parse_args()
    left = load(args.a)
    right = load(args.b)
    shared = sorted(set(left) & set(right))
    rows = []
    excluded = []
    for case in shared:
        a_value = left[case]["degradation"].get(args.metric)
        b_value = right[case]["degradation"].get(args.metric)
        if not isinstance(a_value, (int, float)) or not isinstance(b_value, (int, float)):
            continue
        a_prog = left[case]["metrics"].get("ego_progress_m")
        b_prog = right[case]["metrics"].get("ego_progress_m")
        if isinstance(a_prog, (int, float)) and isinstance(b_prog, (int, float)) \
                and (a_prog < args.min_progress or b_prog < args.min_progress):
            excluded.append({"case": case, "reason": "运动量不足，无法归因于条件",
                             "progress": {args.a_label: a_prog, args.b_label: b_prog}})
            continue
        rows.append({"case": case, args.a_label: a_value, args.b_label: b_value,
                     "difference": round(a_value - b_value, 6)})
    if len(rows) < 2:
        raise SystemExit(f"可用案例不足：{len(rows)}")
    differences = [row["difference"] for row in rows]
    p, combinations = signflip(differences)
    mean_a = sum(row[args.a_label] for row in rows) / len(rows)
    mean_b = sum(row[args.b_label] for row in rows) / len(rows)
    report = {
        "schema": "case-level-condition-compare-v1",
        "metric": args.metric, "a": args.a_label, "b": args.b_label,
        "cases": len(rows), "rows": rows, "excluded": excluded,
        "min_progress_m": args.min_progress,
        "mean_a": round(mean_a, 6), "mean_b": round(mean_b, 6),
        "mean_difference": round(mean_a - mean_b, 6),
        "positive_cases": sum(1 for value in differences if value > 0),
        "p_two_sided_signflip": p, "combinations": combinations,
        "smallest_attainable_p": 2 / total if (total := combinations) else None,
        "note": "独立单位是案例；案例内已先按各自合作基线求 Δ。",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"excluded={len(excluded)} cases={report['cases']} {args.a_label}={mean_a:+.4f} {args.b_label}={mean_b:+.4f} "
          f"diff={report['mean_difference']:+.4f} positive_cases={report['positive_cases']} "
          f"p={p:.4f} (min {report['smallest_attainable_p']:.4f})")
    print("REPORT:", args.out)


if __name__ == "__main__":
    main()
