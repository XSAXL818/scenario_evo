"""从 trace 离线重算修正指标，并按案例（含运动量护栏）比较条件。

历史 matrix.json 汇总里没有 jerk_exposure_fraction / rms 这两个字段，所以旧结论无法直接在新
口径下复核。本脚本只读已落盘的 result.json 与 trace，重算在线窗口内的指标，不需要仿真、
不需要重跑、不花 token。

用法：
  python -X utf8 scripts/rescore_metrics.py --run 'outputs/matrix_pooled/*/*/run_0*' \
      --run 'outputs/matrix_v2/*/*/run_0*' --out outputs/metrics_backfill.json
"""
import argparse
import glob
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_PROGRESS_M = 5.0


def window_metrics(rows, start_s):
    """Recompute the window-normalised comfort metrics from the recorded per-frame block."""
    selected = [row for row in rows if row["time_s"] >= start_s - 1e-6]
    if len(selected) < 2:
        return {}
    duration = selected[-1]["time_s"] - selected[0]["time_s"]
    jerks, weighted, exposed = [], 0.0, 0.0
    for left, right in zip(selected, selected[1:]):
        step = right["time_s"] - left["time_s"]
        block = left.get("performance") or {}
        jerk = block.get("jerk_lon_mps3")
        if isinstance(jerk, (int, float)):
            jerks.append(jerk)
            weighted += jerk * jerk * step
            if block.get("jerk_exceeded"):
                exposed += step
    if not jerks or duration <= 0:
        return {}
    return {
        "observed_s": round(duration, 4),
        "jerk_exposure_s": round(exposed, 4),
        "jerk_exposure_fraction": round(exposed / duration, 6),
        "rms_jerk_mps3": round(math.sqrt(weighted / duration), 6),
        "sample_count": len(jerks),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    seen, records = set(), []
    for pattern in args.run:
        for match in sorted(glob.glob(str(ROOT / pattern))):
            source = Path(match) / "cases" / "online_case" / "result.json"
            if source.is_file():
                source = source
            elif Path(match).is_file():
                source = Path(match)
            else:
                continue
            if source in seen:
                continue
            seen.add(source)
            data = json.loads(source.read_text(encoding="utf-8"))
            periodic = data.get("periodic") or {}
            start_s = (periodic.get("reference_state") or {}).get("time_s")
            trace = data.get("trace") or []
            if start_s is None or not trace:
                continue
            metrics = window_metrics(trace, start_s)
            progress = periodic.get("ego_progress_after_gate_m")
            parts = source.parts
            records.append({
                "run": str(source.relative_to(ROOT)),
                "condition": parts[-6] if len(parts) >= 6 else "unknown",
                "case": parts[-5] if len(parts) >= 5 else "unknown",
                "ego_progress_m": progress,
                "motion_ok": isinstance(progress, (int, float)) and progress >= MIN_PROGRESS_M,
                **metrics,
            })
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"schema": "metrics-backfill-v1",
                                    "min_progress_m": MIN_PROGRESS_M,
                                    "records": records}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"records={len(records)} motion_ok={sum(1 for r in records if r['motion_ok'])}")


if __name__ == "__main__":
    main()
