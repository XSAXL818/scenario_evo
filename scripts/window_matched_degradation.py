"""把消融运行与窗长匹配的合作基线配对，重算 Δ（含运动量护栏）。"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_PROGRESS_M = 5.0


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


def load_run(directory):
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
    reference = json.loads((ROOT / "outputs" / "cooperative_baseline" / "reference.json")
                           .read_text(encoding="utf-8"))["cases"]
    # Matched baselines live under <case>_i<interval>_d<duration>.
    runs = [
        ("matrix_interval_0p5s", "online_monotone", "case_000002_orig", "i0p5_d4"),
        ("matrix_interval_1s", "online_monotone", "case_000002_orig", "i1_d4"),
        ("matrix_task_comfort", "online_monotone", "case_000002_orig", "i1_d4"),
        ("matrix_interval_0p5s", "online_monotone", "case_000003", "i0p5_d4"),
        ("matrix_interval_1s", "online_monotone", "case_000003", "i1_d4"),
        ("matrix_task_comfort", "online_monotone", "case_000003", "i1_d4"),
        ("matrix_interval_0p5s", "rule", "case_000002_orig", "i0p5_d4"),
        ("matrix_interval_1s", "rule", "case_000002_orig", "i1_d4"),
        ("matrix_interval_0p5s", "rule", "case_000003", "i0p5_d4"),
        ("matrix_interval_1s", "rule", "case_000003", "i1_d4"),
    ]
    print(f"{'matrix':24s} {'cond':17s} {'case':18s} {'n':>2s} {'d_jfrac':>9s} "
          f"{'d_rms':>8s} {'d_prog':>8s} {'motion':>7s}")
    rows = []
    for matrix, condition, case, tag in runs:
        label = f"{case}_{tag}"
        base_entry = reference.get(label)
        if not base_entry:
            print(f"{matrix:24s} {condition:17s} {case:18s}  缺少匹配基线 {label}")
            continue
        base = base_entry["metrics"]
        directory = ROOT / "outputs" / matrix / condition / case / "run_00"
        current = load_run(directory)
        if not current:
            print(f"{matrix:24s} {condition:17s} {case:18s}  运行结果缺失")
            continue
        progress = current.get("ego_progress_m")
        baseline_progress = base.get("ego_progress_m")
        # Relative guard: absolute metres mean nothing without the window length. A run that got
        # less than a quarter of the way the baseline got, in the same window, cannot be attributed
        # to the condition; anything above the floor is legitimate slow-but-moving traffic.
        floor = max(1.0, 0.25 * baseline_progress) if isinstance(baseline_progress, (int, float)) else 1.0
        motion_ok = isinstance(progress, (int, float)) and progress >= floor
        def delta(key):
            left, right = current.get(key), base.get(key)
            return left - right if isinstance(left, (int, float)) and isinstance(right, (int, float)) else None
        def per_metre(entry, key):
            """Jerk normalised by distance travelled: the confound-free form."""
            value = entry.get(key)
            distance = entry.get("ego_progress_m")
            if isinstance(value, (int, float)) and isinstance(distance, (int, float)) and distance > 0.5:
                return value / distance
            return None

        row = {"matrix": matrix, "condition": condition, "case": case, "label": label,
               "d_jerk_exposure_fraction": delta("jerk_exposure_fraction"),
               "d_rms_jerk_mps3": delta("rms_jerk_mps3"),
               "d_ego_progress_m": delta("ego_progress_m"),
               "motion_floor_m": round(floor, 3),
               "jerk_exposure_per_m": {"run": per_metre(current, "jerk_exposure_s"),
                                       "reference": per_metre(base, "jerk_exposure_s")},
               "rms_jerk_per_m": {"run": per_metre(current, "rms_jerk_mps3"),
                                  "reference": per_metre(base, "rms_jerk_mps3")},
               "motion_ok": motion_ok,
               "reference_window_s": base.get("observed_s"),
               "run_window_s": current.get("observed_s")}
        rows.append(row)
        fmt = lambda value: "—" if value is None else f"{value:+.3f}"
        print(f"{matrix:24s} {condition:17s} {case:18s} {1:2d} "
              f"{fmt(row['d_jerk_exposure_fraction']):>9s} {fmt(row['d_rms_jerk_mps3']):>8s} "
              f"{fmt(row['d_ego_progress_m']):>8s} {('ok' if motion_ok else 'STATIONARY'):>7s}")
    out = ROOT / "outputs" / "window_matched_degradation.json"
    out.write_text(json.dumps({"schema": "window-matched-degradation-v1",
                               "min_progress_m": MIN_PROGRESS_M, "rows": rows},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    usable = [row for row in rows if row["motion_ok"]]
    print(f"\n可解释行 {len(usable)}/{len(rows)} -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
