"""按条件统计“找到的最坏情况”，这是测试生成器的主指标而非均值。

用法：
  python -X utf8 scripts/worst_case.py --matrix outputs/matrix_pooled/matrix.json \
      --matrix outputs/matrix_queue_v1/matrix.json --out outputs/worst_case.json

输出每个 (矩阵, 条件) 的样本量、最差 min RSS 余量、均值、最小 TTC、以及深度超过给定阈值的运行数。
"""
import argparse
import json
from pathlib import Path

CONDITIONS = ("online_monotone", "online_full", "online_none", "rule", "random")


def rows_for(matrix, condition):
    summary = (matrix.get("conditions") or {}).get(condition) or {}
    rows = []
    for runs in (summary.get("cases") or {}).values():
        for run in runs:
            if run.get("status") == "ok" and isinstance(run.get("min_rss_margin_m"), (int, float)):
                rows.append(run)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="append", required=True)
    parser.add_argument("--depth", type=float, default=-5.0,
                        help="把 min RSS 余量低于该值算作“深度违例”")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = {"schema": "worst-case-v1", "depth_threshold_m": args.depth, "families": {}}
    header = f"{'family':24s} {'condition':16s} {'n':>3s} {'worst RSS':>10s} {'mean':>8s} {'least TTC':>10s} {'deep>=5m':>9s}"
    print(header)
    for path in args.matrix:
        matrix = json.loads(Path(path).read_text(encoding="utf-8"))
        family = Path(path).parent.name
        family_report = {}
        for condition in CONDITIONS:
            rows = rows_for(matrix, condition)
            if not rows:
                continue
            rss = [row["min_rss_margin_m"] for row in rows]
            ttcs = [row["min_ttc_s"] for row in rows if isinstance(row.get("min_ttc_s"), (int, float))]
            deep = sum(1 for value in rss if value <= args.depth)
            entry = {"n": len(rows), "worst_min_rss_margin_m": min(rss),
                     "mean_min_rss_margin_m": sum(rss) / len(rss),
                     "least_min_ttc_s": min(ttcs) if ttcs else None,
                     "deep_runs": deep,
                     "tokens": sum(row.get("tokens") or 0 for row in rows),
                     "values": sorted(rss)}
            family_report[condition] = entry
            print(f"{family:24s} {condition:16s} {entry['n']:3d} {entry['worst_min_rss_margin_m']:10.3f} "
                  f"{entry['mean_min_rss_margin_m']:8.3f} "
                  f"{(entry['least_min_ttc_s'] if entry['least_min_ttc_s'] is not None else float('nan')):10.3f} "
                  f"{entry['deep_runs']:9d}")
        report["families"][family] = family_report
        print()
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
