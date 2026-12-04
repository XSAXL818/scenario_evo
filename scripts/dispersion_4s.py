"""4 s 窗口的物理离散度：同一 (案例, 条件, 窗口) 重复运行的单位里程 jerk 比值分布。"""
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "outputs" / "cooperative_baseline" / "reference.json"


def window_metrics(rows, start_s):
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
    return {"observed_s": round(duration, 4),
            "jerk_exposure_fraction": round(exposed / duration, 6),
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
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))["cases"]
    print(f"{'case':18s} {'repeat':8s} {'prog':>6s} {'jfrac':>7s} {'rms':>7s} "
          f"{'per_m':>7s} {'ratio':>6s}")
    groups = {}
    for case, tag in (("case_000002_orig", "i0p5_d4"), ("case_000003", "i0p5_d4")):
        base = reference[f"{case}_{tag}"]["metrics"]
        base_per_m = None
        if base.get("rms_jerk_mps3") and (base.get("ego_progress_m") or 0) > 0.5:
            base_per_m = base["rms_jerk_mps3"] / base["ego_progress_m"]
        root = ROOT / "outputs" / "disp4s" / "rule" / case
        for directory in sorted(p for p in root.glob("run_*") if p.is_dir()):
            metrics = run_metrics(directory)
            if not metrics:
                print(f"{case:18s} {directory.name:8s} 结果缺失")
                continue
            progress = metrics.get("ego_progress_m") or 0.0
            per_m = (metrics["rms_jerk_mps3"] / progress) if progress > 0.5 else None
            ratio = (per_m / base_per_m) if (per_m and base_per_m) else None
            if ratio is not None:
                groups.setdefault(case, []).append(ratio)
            print(f"{case:18s} {directory.name:8s} {progress:6.2f} "
                  f"{metrics['jerk_exposure_fraction']:7.3f} {metrics['rms_jerk_mps3']:7.2f} "
                  f"{(per_m if per_m is not None else float('nan')):7.3f} "
                  f"{(ratio if ratio is not None else float('nan')):6.2f}")
    print()
    for case, ratios in groups.items():
        print(f"{case:18s} n={len(ratios)} ratios={[round(r, 2) for r in ratios]} "
              f"mean={statistics.mean(ratios):.2f} sd={statistics.pstdev(ratios):.3f} "
              f"range={max(ratios) - min(ratios):.2f}")
    if groups:
        all_values = [value for values in groups.values() for value in values]
        print(f"合并 n={len(all_values)} sd={statistics.pstdev(all_values):.3f} "
              f"极差={max(all_values) - min(all_values):.2f} "
              f"全部>1={all(v > 1 for v in all_values)}")


if __name__ == "__main__":
    main()
