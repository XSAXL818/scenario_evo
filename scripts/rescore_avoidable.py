"""用可避免性判据离线重算已有运行，不需要重跑仿真、不调用模型。

用法：
  python -X utf8 scripts/rescore_avoidable.py --run outputs/matrix_pooled --run outputs/matrix_queue_v1 \
      --out outputs/avoidability_rescore.json

主指标改为：自车本可避免却没避免的冲突（策略失误），而不是单纯的接近程度。
"""
import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario_evo.criteria import avoidability


def iter_runs(patterns):
    seen = set()
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if not matches:
            matches = [pattern]
        for match in matches:
            path = Path(match)
            candidate = path / "cases" / "online_case" / "result.json"
            source = candidate if candidate.is_file() else (path if path.is_file() else None)
            if source is None or source in seen:
                continue
            seen.add(source)
            yield source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = []
    for source in iter_runs(args.run):
        data = json.loads(source.read_text(encoding="utf-8"))
        periodic = data.get("periodic") or {}
        start_s = (periodic.get("reference_state") or {}).get("time_s")
        if start_s is None or not data.get("trace"):
            continue
        parts = source.parts
        # .../<matrix>/<condition>/<case_id>/<run_NN>/cases/online_case/result.json
        condition = parts[-6] if len(parts) >= 6 else "unknown"
        case_id = parts[-5] if len(parts) >= 5 else "unknown"
        run_name = parts[-4] if len(parts) >= 4 else "unknown"
        family = parts[-7] if len(parts) >= 7 else "unknown"
        report = avoidability(data["trace"], start_s, periodic.get("rss"))
        records.append({
            "run": str(source), "condition": condition, "case_id": case_id, "run_name": run_name,
            "family": family,
            "avoidable_violation_exposure_s": report.get("avoidable_violation_exposure_s"),
            "unavoidable_violation_exposure_s": report.get("unavoidable_violation_exposure_s"),
            "avoidable_violation_frames": report.get("avoidable_violation_frames"),
            "worst_avoidable_margin_m": report.get("worst_avoidable_margin_m"),
            "worst_unavoidable_margin_m": report.get("worst_unavoidable_margin_m"),
            "peak_required_deceleration_mps2": report.get("peak_required_deceleration_mps2"),
        })
    groups = {}
    for record in records:
        groups.setdefault(record["condition"], []).append(record)
    summary = {}
    for condition, rows in sorted(groups.items()):
        def mean_of(key):
            values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
            return statistics.fmean(values) if values else None
        avoidable = [row["worst_avoidable_margin_m"] for row in rows
                     if isinstance(row.get("worst_avoidable_margin_m"), (int, float))]
        summary[condition] = {
            "n": len(rows),
            "runs_with_avoidable_violation": sum(
                1 for row in rows if (row.get("avoidable_violation_frames") or 0) > 0),
            "mean_avoidable_exposure_s": mean_of("avoidable_violation_exposure_s"),
            "mean_unavoidable_exposure_s": mean_of("unavoidable_violation_exposure_s"),
            "worst_avoidable_margin_m": min(avoidable) if avoidable else None,
            "mean_peak_required_decel_mps2": mean_of("peak_required_deceleration_mps2"),
        }
    report = {"schema": "avoidability-rescore-v1", "sources": args.run,
              "records": records, "summary": summary,
              "note": "离线重算，不改动任何原始产物；可避免性假设见 AVOIDABILITY_V1。"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'condition':18s} {'n':>3s} {'avoidable runs':>15s} {'mean avoidable s':>17s} "
          f"{'mean unavoidable s':>19s} {'worst avoidable m':>18s} {'peak req decel':>15s}")
    for condition, entry in summary.items():
        def fmt(value, digits=3):
            return "—" if value is None else f"{value:.{digits}f}"
        print(f"{condition:18s} {entry['n']:3d} {entry['runs_with_avoidable_violation']:15d} "
              f"{fmt(entry['mean_avoidable_exposure_s'], 2):>17s} "
              f"{fmt(entry['mean_unavoidable_exposure_s'], 2):>19s} "
              f"{fmt(entry['worst_avoidable_margin_m']):>18s} "
              f"{fmt(entry['mean_peak_required_decel_mps2'], 2):>15s}")
    print("RESCORE:", args.out)


if __name__ == "__main__":
    main()
