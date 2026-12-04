"""案例级单位里程 jerk 比值：用已落盘的 rule / random 运行与其窗长匹配基线。

比值 = (rms_jerk / 自车里程) 运行 ÷ 同式参照。比值 > 1 表示"每米更颠"。
运动量护栏是相对的（运行里程至少达到参照的 25%），因为绝对米数离开窗口长度没有意义。
"""
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "outputs" / "cooperative_baseline" / "reference.json"
MIN_FRACTION_OF_BASELINE = 0.25


def window_metrics(rows, start_s):
    selected = [row for row in rows if row["time_s"] >= start_s - 1e-6]
    if len(selected) < 2:
        return {}
    duration = selected[-1]["time_s"] - selected[0]["time_s"]
    jerks, weighted = [], 0.0
    for left, right in zip(selected, selected[1:]):
        step = right["time_s"] - left["time_s"]
        jerk = (left.get("performance") or {}).get("jerk_lon_mps3")
        if isinstance(jerk, (int, float)):
            jerks.append(jerk)
            weighted += jerk * jerk * step
    if not jerks or duration <= 0:
        return {}
    return {"observed_s": round(duration, 4),
            "rms_jerk_mps3": round(math.sqrt(weighted / duration), 6)}


def run_metrics(directory):
    result = Path(directory) / "cases" / "online_case" / "result.json"
    if not result.is_file():
        return None
    data = json.loads(result.read_text(encoding="utf-8"))
    periodic = data.get("periodic") or {}
    start_s = (periodic.get("reference_state") or {}).get("time_s")
    trace = data.get("trace") or []
    if start_s is None or not trace:
        return None
    metrics = window_metrics(trace, start_s)
    metrics["ego_progress_m"] = periodic.get("ego_progress_after_gate_m")
    return metrics


def main():
    roots = sys.argv[1:] or ["outputs/rule_news", "outputs/random_news"]
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))["cases"]
    print(f"{'run root':18s} {'case':40s} {'prog':>6s} {'base':>6s} {'per_m':>7s} "
          f"{'ref/m':>7s} {'ratio':>6s}")
    groups = {}
    for root_name in roots:
        root = ROOT / root_name
        for directory in sorted(p for p in root.iterdir() if p.is_dir()):
            label = directory.name
            base_entry = reference.get(label)
            if not base_entry:
                continue
            base = base_entry["metrics"]
            metrics = run_metrics(directory)
            if not metrics:
                print(f"{root_name:18s} {label:40s} 结果缺失")
                continue
            progress = metrics.get("ego_progress_m") or 0.0
            base_progress = base.get("ego_progress_m") or 0.0
            floor = max(1.0, MIN_FRACTION_OF_BASELINE * base_progress)
            if progress < floor or progress <= 0.5 or base_progress <= 0.5:
                print(f"{root_name:18s} {label:40s} {progress:6.2f} {base_progress:6.2f}  "
                      f"运动量不足（下限 {floor:.1f} m）")
                continue
            base_per_m = (base.get("rms_jerk_mps3") or 0) / base_progress
            run_per_m = metrics["rms_jerk_mps3"] / progress
            ratio = run_per_m / base_per_m if base_per_m else None
            if ratio is not None:
                groups.setdefault(root_name, []).append(ratio)
            print(f"{root_name:18s} {label:40s} {progress:6.2f} {base_progress:6.2f} "
                  f"{run_per_m:7.3f} {base_per_m:7.3f} "
                  f"{(ratio if ratio is not None else float('nan')):6.2f}")
    print()
    for group, ratios in groups.items():
        ratios_sorted = sorted(ratios)
        print(f"{group:18s} n={len(ratios)} 比值={[round(r, 2) for r in ratios_sorted]}")
        print(f"{'':18s} 均值={statistics.mean(ratios):.2f} 中位={statistics.median(ratios):.2f} "
              f"SD={statistics.pstdev(ratios):.3f} >1 的比例={sum(1 for r in ratios if r > 1)}/{len(ratios)}")
    payload = {"schema": "per-metre-ratio-v1",
               "min_fraction_of_baseline": MIN_FRACTION_OF_BASELINE,
               "groups": {k: [round(r, 4) for r in v] for k, v in groups.items()}}
    (ROOT / "outputs" / "per_metre_ratio.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
