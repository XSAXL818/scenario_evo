"""用通行机会判据离线重算已有运行，不需要重跑仿真、不调用模型。

用法：
  python -X utf8 scripts/rescore_passage.py --run 'outputs/matrix_pooled/online_*/case_*/run_0*' \
      --out outputs/passage_rescore.json

回答的问题是：这次停滞是"无路可走"还是"自车本可以走却没走"。
"""
import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario_evo.criteria import passage_opportunity


def iter_runs(patterns):
    seen = set()
    for pattern in patterns:
        matches = sorted(glob.glob(pattern)) or [pattern]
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
        report = passage_opportunity(data["trace"], start_s, periodic.get("rss"))
        parts = source.parts
        records.append({
            "run": str(source),
            "matrix": parts[-7] if len(parts) >= 7 else "unknown",
            "condition": parts[-6] if len(parts) >= 6 else "unknown",
            "case_id": parts[-5] if len(parts) >= 5 else "unknown",
            "run_name": parts[-4] if len(parts) >= 4 else "unknown",
            "verdict": report.get("verdict"),
            "opportunity_fraction": report.get("opportunity_fraction"),
            "missed_opportunity_exposure_s": report.get("missed_opportunity_exposure_s"),
            "unavoidable_block_exposure_s": report.get("unavoidable_block_exposure_s"),
            "mean_headroom_mps": report.get("mean_headroom_mps"),
            "median_allowed_speed_mps": report.get("median_allowed_speed_mps"),
            "max_allowed_speed_mps": report.get("max_allowed_speed_mps"),
            "observed_duration_s": report.get("observed_duration_s"),
        })
    groups = {}
    for record in records:
        groups.setdefault(record["condition"], []).append(record)
    summary = {}
    for condition, rows in sorted(groups.items()):
        def mean_of(key):
            values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
            return round(statistics.fmean(values), 4) if values else None
        verdicts = {}
        for row in rows:
            verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
        summary[condition] = {
            "n": len(rows),
            "verdicts": verdicts,
            "mean_opportunity_fraction": mean_of("opportunity_fraction"),
            "mean_missed_opportunity_s": mean_of("missed_opportunity_exposure_s"),
            "mean_unavoidable_block_s": mean_of("unavoidable_block_exposure_s"),
            "mean_headroom_mps": mean_of("mean_headroom_mps"),
            "mean_median_allowed_speed_mps": mean_of("median_allowed_speed_mps"),
        }
    report = {"schema": "passage-rescore-v1", "sources": args.run,
              "records": records, "summary": summary,
              "note": "离线重算，不改动原始产物；判据见 criteria.PASSAGE_V1。"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'condition':18s} {'n':>3s} {'opp frac':>9s} {'missed s':>9s} "
          f"{'blocked s':>10s} {'headroom':>9s}  verdicts")
    for condition, entry in summary.items():
        def fmt(value, digits=2):
            return "—" if value is None else f"{value:.{digits}f}"
        print(f"{condition:18s} {entry['n']:3d} {fmt(entry['mean_opportunity_fraction']):>9s} "
              f"{fmt(entry['mean_missed_opportunity_s']):>9s} "
              f"{fmt(entry['mean_unavoidable_block_s']):>10s} "
              f"{fmt(entry['mean_headroom_mps']):>9s}  {entry['verdicts']}")
    print("RESCORE:", args.out)


if __name__ == "__main__":
    main()
