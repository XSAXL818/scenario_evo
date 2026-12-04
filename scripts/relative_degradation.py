"""按合作基线计算每次运行的相对退化。

用法：
  python -X utf8 scripts/relative_degradation.py \
      --reference outputs/cooperative_baseline/reference.json \
      --run 'outputs/matrix_v3/online_full/case_000003/run_0*' \
      --run 'outputs/matrix_v4/online_monotone/case_000003/run_0*' \
      --out outputs/relative_degradation.json

退化 = 相对合作基线变差多少。rss 余量更负、TTC 更小、jerk 暴露更长、自车进度更少都算退化。
"""
import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.degradation import METRICS, degradation_vector, verdict

INCOMPARABLE_WINDOW = 0.6  # seconds; a shorter window cannot be compared to a longer one
MIN_PROGRESS_M = 5.0       # below this the ego never really moved (EXPERIMENT_LEDGER L4.2)


def iter_runs(patterns):
    seen = set()
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)) or [pattern]:
            path = Path(match)
            candidate = path / "cases" / "online_case" / "result.json"
            source = candidate if candidate.is_file() else (path if path.is_file() else None)
            if source is None or source in seen:
                continue
            seen.add(source)
            yield source


def metrics_of(result):
    performance = (result.get("performance") or {}).get("online_phase") or {}
    safety = performance.get("safety") or {}
    comfort = performance.get("comfort") or {}
    return {
        "min_rss_margin_m": safety.get("min_rss_margin_m"),
        "min_box_ttc_s": safety.get("min_box_ttc_s"),
        "jerk_exposure_s": comfort.get("jerk_exposure_s"),
        "jerk_exposure_fraction": comfort.get("jerk_exposure_fraction"),
        "rms_jerk_mps3": comfort.get("rms_jerk_mps3"),
        "lat_jerk_exposure_s": comfort.get("lat_jerk_exposure_s"),
        "ego_progress_m": (result.get("periodic") or {}).get("ego_progress_after_gate_m"),
        "severity": (result.get("failure_evaluation") or {}).get("severity"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text(encoding="utf-8"))["cases"]
    # Key by the reference label, which cooperative_baseline is required to set to the case
    # directory name used by the matrices (e.g. queue_000001). Deriving the key from the
    # scenario's own directory name silently mismatches on every renamed collection.
    by_case = {label: entry["metrics"] for label, entry in reference.items()}
    records = []
    skipped = []
    for source in iter_runs(args.run):
        data = json.loads(source.read_text(encoding="utf-8"))
        parts = source.parts
        # Resolve the label by lookup rather than by a fixed offset: an output tree without the
        # run_NN level shifts every index, and a mismatched label is silently "no reference".
        case_id = next((part for part in reversed(parts) if part in by_case), "unknown")
        base = by_case.get(case_id)
        if base is None:
            skipped.append({"run": str(source), "reason": "no reference for this case"})
            continue
        current = metrics_of(data)
        window_note = None
        try:
            reference_entry = next(v for k, v in reference.items() if k == case_id)
            ref_s = (reference_entry.get("metrics") or {}).get("observed_s")
            run_s = (((data.get("performance") or {}).get("online_phase") or {})
                     .get("observed_duration_s"))
            if ref_s is not None and run_s is not None and abs(run_s - ref_s) > INCOMPARABLE_WINDOW:
                window_note = f"窗长不一致：运行 {run_s}s vs 参照 {ref_s}s，delta 不可比"
        except StopIteration:
            window_note = None
        entry = degradation_vector(current, base)
        deltas, worse = entry["deltas"], entry["worse"]
        records.append({"run": str(source),
                        "matrix": parts[-7] if len(parts) >= 7 else "unknown",
                        "condition": parts[-6] if len(parts) >= 6 else "unknown",
                        "case_id": case_id, "metrics": current, "reference": base,
                        "degradation": deltas, "worse_metric_count": worse,
                        "compared_metric_count": entry["compared"],
                        "verdict": "incomparable" if window_note else verdict(entry),
                        "motion_ok": isinstance(current.get("ego_progress_m"), (int, float))
                                     and current["ego_progress_m"] >= MIN_PROGRESS_M,
                        "window_note": window_note})
    groups = {}
    excluded = [record for record in records if not record.get("motion_ok")]
    for record in records:
        if not record.get("motion_ok"):
            continue  # Kept in records for diagnosis, never in the summary.
        groups.setdefault(record["condition"], []).append(record)
    summary = {}
    for condition, rows in sorted(groups.items()):
        entry = {"n": len(rows),
                 "mean_worse_metric_count": round(statistics.fmean(
                     r["worse_metric_count"] for r in rows), 3)}
        for metric, _ in METRICS:
            values = [r["degradation"][metric] for r in rows
                      if r["degradation"].get(metric) is not None]
            entry[f"mean_d_{metric}"] = round(statistics.fmean(values), 4) if values else None
        summary[condition] = entry
    report = {"schema": "relative-degradation-v2", "reference": str(args.reference),
              "min_progress_m": MIN_PROGRESS_M,
              "motion_excluded": [{"run": item["run"], "case": item["case_id"],
                                   "ego_progress_m": item["metrics"].get("ego_progress_m")}
                                  for item in excluded],
              "records": records, "summary": summary, "skipped": skipped,
              "note": "退化 > 0 表示比合作基线更差；每项方向已归一，正值恒为更差。"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = [metric for metric, _direction in METRICS]
    header = (f"{'condition':22s} {'n':>3s} {'worse':>6s} "
              + " ".join(f"{'d_' + name[:14]:>16s}" for name in columns))
    print(header)
    for condition, entry in summary.items():
        def fmt(value):
            return "—" if value is None else f"{value:+.3f}"
        cells = " ".join(f"{fmt(entry.get('mean_d_' + name)):>16s}" for name in columns)
        print(f"{condition:22s} {entry['n']:3d} {entry['mean_worse_metric_count']:6.2f} {cells}")
    if skipped:
        print(f"skipped {len(skipped)} run(s) without a reference")
    print("REPORT:", args.out)


if __name__ == "__main__":
    main()
