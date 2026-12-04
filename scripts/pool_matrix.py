"""合并多个 matrix.json 成一份可用于统计的汇总矩阵。

用法：
  python -X utf8 scripts/pool_matrix.py --matrix outputs/matrix_v2/matrix.json \
      --matrix outputs/matrix_v3/matrix.json --exclude-case case_000001 --out outputs/matrix_pooled

被排除的案例不进入统计，但仍保留在原始矩阵里作为证据。
"""
import argparse
import json
import statistics
from pathlib import Path

NUMERIC = ("min_ttc_s", "tet_s", "min_rss_margin_m", "rss_violation_exposure_s",
           "jerk_exposure_s", "max_abs_jerk_mps3", "rms_jerk_mps3", "ego_progress_m",
           "requests", "tokens", "directives")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="append", required=True)
    parser.add_argument("--exclude-case", action="append", default=[])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    excluded = set(args.exclude_case)
    conditions = {}
    records = []
    for path in args.matrix:
        matrix = json.loads(Path(path).read_text(encoding="utf-8"))
        for condition, summary in (matrix.get("conditions") or {}).items():
            for case_id, runs in summary.get("cases", {}).items():
                if case_id in excluded:
                    continue
                conditions.setdefault(condition, {}).setdefault(case_id, []).extend(runs)
                for run in runs:
                    if run.get("status") == "ok":
                        records.append({"condition": condition, "case_id": case_id,
                                        "source": path, **run})
    report = {"schema": "experiment-matrix-pooled-v1", "sources": args.matrix,
              "excluded_cases": sorted(excluded), "conditions": {}, "records": records}
    for condition, cases in sorted(conditions.items()):
        rows = [row for runs in cases.values() for row in runs if row.get("status") == "ok"]
        summary = {"n": len(rows), "cases": cases}
        for key in NUMERIC:
            values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
            summary[key] = {"mean": statistics.fmean(values) if values else None,
                            "std": statistics.pstdev(values) if len(values) > 1 else None,
                            "min": min(values) if values else None,
                            "max": max(values) if values else None, "n": len(values)}
        summary["severity_counts"] = {}
        for row in rows:
            name = row.get("severity")
            summary["severity_counts"][name] = summary["severity_counts"].get(name, 0) + 1
        summary["no_test_pressure_rate"] = (
            sum(1 for row in rows if row.get("no_test_pressure") is True) / len(rows) if rows else None)
        summary["collision_rate"] = (
            sum(1 for row in rows if row.get("any_collision") is True) / len(rows) if rows else None)
        report["conditions"][condition] = summary
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "matrix.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 合并后的实验矩阵", "",
             "包含案例：" + ", ".join(sorted({row["case_id"] for row in records})),
             "排除案例：" + (", ".join(sorted(excluded)) or "无"), "",
             "| 条件 | n | severity 分布 | min RSS 均值 | RSS 暴露均值 | jerk 暴露均值 | 自车进度均值 | 请求 | token |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for condition, summary in report["conditions"].items():
        def mean_of(key, digits=3):
            value = (summary.get(key) or {}).get("mean")
            return "—" if value is None else f"{value:.{digits}f}"
        severity = ", ".join(f"{key}×{value}" for key, value in sorted(
            summary["severity_counts"].items(), key=lambda item: str(item[0])))
        lines.append(f"| {condition} | {summary['n']} | {severity} | {mean_of('min_rss_margin_m')} | "
                     f"{mean_of('rss_violation_exposure_s', 2)} | {mean_of('jerk_exposure_s', 2)} | "
                     f"{mean_of('ego_progress_m', 2)} | {mean_of('requests', 0)} | {mean_of('tokens', 0)} |")
    (out / "matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for condition, summary in report["conditions"].items():
        print(condition, "n=", summary["n"], summary["severity_counts"], flush=True)
    print("POOLED:", out)


if __name__ == "__main__":
    main()
