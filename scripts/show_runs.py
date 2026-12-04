"""打印合并矩阵中每个条件的逐次结果，便于检查方向一致性与离群点。

用法：
  python -X utf8 scripts/show_runs.py --matrix outputs/matrix_pooled/matrix.json
"""
import argparse
import json
from pathlib import Path

FIELDS = ("severity", "min_rss_margin_m", "rss_violation_exposure_s",
          "jerk_exposure_s", "ego_progress_m", "min_ttc_s", "no_test_pressure")


def flatten(data):
    """Accept a single-matrix report (conditions -> cases -> runs) as well as a pooled one."""
    records = []
    for condition, summary in (data.get("conditions") or {}).items():
        for case_id, runs in (summary.get("cases") or {}).items():
            for run in runs:
                records.append({"condition": condition, "case_id": case_id, **run})
    return records


def format_value(value):
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", required=True)
    parser.add_argument("--condition", action="append", default=None)
    args = parser.parse_args()
    data = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
    conditions = args.condition or list((data.get("conditions") or {}).keys())
    records = data.get("records") or flatten(data)
    header = f"{'case':18s} {'run':8s} " + " ".join(f"{field[:14]:>14s}" for field in FIELDS)
    for condition in conditions:
        rows = [row for row in records if row.get("condition") == condition]
        print(f"== {condition} (n={len(rows)})")
        print(header)
        for row in sorted(rows, key=lambda item: (item.get("case_id") or "", item.get("run") or "")):
            cells = " ".join(f"{format_value(row.get(field)):>14s}" for field in FIELDS)
            print(f"{row.get('case_id', ''):18s} {row.get('run', ''):8s} {cells}")
        print()


if __name__ == "__main__":
    main()
