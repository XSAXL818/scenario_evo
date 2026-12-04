"""P1（E4 提案）：全量重算相对退化并做指标混淆审计，0 token、0 次模型调用。

回答三个问题：
1. min RSS 余量是否只是"自车进度"的像？（秩相关）
2. 有多少条记录因为决策窗口不同或自车停滞而不可直接引用？
3. 按案例而不是按族看，Δjerk 结论还成立吗？

用法：
  python -X utf8 scripts/audit_metric_confound.py --reference outputs/cooperative_baseline/reference.json \
      --out outputs/metric_confound_audit.json
"""
import argparse
import glob
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Every matrix that holds finished periodic runs. Broad on purpose: the earlier scope missed
# runs that already existed, which is exactly the failure mode this audit is meant to catch.
DEFAULT_GLOBS = (
    "outputs/matrix_pooled/*/*/run_0*",
    "outputs/matrix_v2/*/*/run_0*",
    "outputs/matrix_v3/*/*/run_0*",
    "outputs/matrix_v4/*/*/run_0*",
    "outputs/matrix_v5a/*/*/run_0*",
    "outputs/matrix_v5b/*/*/run_0*",
    "outputs/matrix_queue_v1/*/*/run_0*",
    "outputs/matrix_random_baseline/*/*/run_0*",
    "outputs/matrix_interval_0p5s/*/*/run_0*",
    "outputs/matrix_interval_1s/*/*/run_0*",
    "outputs/matrix_task_comfort/*/*/run_0*",
)

# Case labels that differ between the reference file and the matrix directories.
CASE_ALIASES = {
    "cases_case_000002": "case_000002_orig",
}


def spearman(pairs):
    """Rank correlation without numpy; ties get average ranks."""
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        index = 0
        while index < len(order):
            end = index
            while end + 1 < len(order) and values[order[end + 1]] == values[order[index]]:
                end += 1
            average = (index + end) / 2.0 + 1.0
            for position in range(index, end + 1):
                out[order[position]] = average
            index = end + 1
        return out
    if len(pairs) < 3:
        return None
    xs = ranks([p[0] for p in pairs])
    ys = ranks([p[1] for p in pairs])
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    numerator = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    denominator = (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
    return None if denominator == 0 else numerator / denominator


def iter_runs(globs):
    seen = set()
    for pattern in globs:
        for match in sorted(glob.glob(str(ROOT / pattern))):
            source = Path(match) / "cases" / "online_case" / "result.json"
            if not source.is_file() or source in seen:
                continue
            seen.add(source)
            yield source


def metrics_of(result):
    performance = (result.get("performance") or {}).get("online_phase") or {}
    safety = performance.get("safety") or {}
    comfort = performance.get("comfort") or {}
    return {
        "min_rss_margin_m": safety.get("min_rss_margin_m"),
        "jerk_exposure_s": comfort.get("jerk_exposure_s"),
        "ego_progress_m": (result.get("periodic") or {}).get("ego_progress_after_gate_m"),
        "severity": (result.get("failure_evaluation") or {}).get("severity"),
        "observed_s": performance.get("observed_duration_s"),
        "no_test_pressure": (result.get("stagnation") or {}).get("no_test_pressure"),
        "decisions": len((result.get("periodic") or {}).get("decisions") or []),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--glob", action="append", default=[])
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text(encoding="utf-8"))["cases"]
    reference_s = {}
    for label, entry in reference.items():
        reference_s[label] = entry.get("metrics", {}).get("observed_s")

    by_case, unpaired = [], []
    for source in iter_runs(tuple(args.glob) or DEFAULT_GLOBS):
        data = json.loads(source.read_text(encoding="utf-8"))
        parts = source.parts
        label = parts[-5]
        label = CASE_ALIASES.get(label, label)
        base = reference.get(label)
        current = metrics_of(data)
        if base is None:
            unpaired.append({"run": str(source.relative_to(ROOT)), "case": label})
            continue
        ref_metrics = base.get("metrics") or {}
        ref_s = ref_metrics.get("observed_s")
        invalid = []
        if ref_s is not None and current["observed_s"] is not None \
                and abs(current["observed_s"] - ref_s) > 0.6:
            invalid.append(f"决策窗口不同：运行 {current['observed_s']}s vs 参照 {ref_s}s")
        if (current["jerk_exposure_s"] or 0) == 0 and (current["ego_progress_m"] or 0) < 1.0:
            invalid.append("自车停滞：jerk 暴露恒为 0，Δjerk 只是'没动'的构造性结果")
        by_case.append({
            "run": str(source.relative_to(ROOT)),
            "matrix": parts[-7], "condition": parts[-6], "case": label,
            "metrics": current,
            "reference": {"min_rss_margin_m": ref_metrics.get("min_rss_margin_m"),
                          "jerk_exposure_s": ref_metrics.get("jerk_exposure_s"),
                          "ego_progress_m": ref_metrics.get("ego_progress_m"),
                          "observed_s": ref_s},
            "d_min_rss_margin_m": None if current["min_rss_margin_m"] is None
                or ref_metrics.get("min_rss_margin_m") is None else
                round(current["min_rss_margin_m"] - ref_metrics["min_rss_margin_m"], 4),
            "d_jerk_exposure_s": None if current["jerk_exposure_s"] is None
                or ref_metrics.get("jerk_exposure_s") is None else
                round(current["jerk_exposure_s"] - ref_metrics["jerk_exposure_s"], 4),
            "d_ego_progress_m": None if current["ego_progress_m"] is None
                or ref_metrics.get("ego_progress_m") is None else
                round(current["ego_progress_m"] - ref_metrics["ego_progress_m"], 4),
            "invalid": invalid,
        })

    valid = [row for row in by_case if not row["invalid"]]
    # Confound test on condition means: does min RSS rank follow ego progress rank?
    groups = {}
    for row in valid:
        groups.setdefault(row["condition"], []).append(row)
    condition_means = {}
    for condition, rows in groups.items():
        def mean(key):
            values = [r["metrics"].get(key) for r in rows
                      if isinstance(r["metrics"].get(key), (int, float))]
            return round(statistics.fmean(values), 4) if values else None
        condition_means[condition] = {"n": len(rows),
                                      "mean_min_rss": mean("min_rss_margin_m"),
                                      "mean_progress": mean("ego_progress_m"),
                                      "mean_jerk": mean("jerk_exposure_s")}
    pairs = [(entry["mean_min_rss"], entry["mean_progress"])
             for entry in condition_means.values()
             if entry["mean_min_rss"] is not None and entry["mean_progress"] is not None]
    rho = spearman(pairs)

    per_case = {}
    for row in valid:
        per_case.setdefault((row["case"], row["condition"]), []).append(row)
    case_summary = {}
    for (case, condition), rows in sorted(per_case.items()):
        values = [r["d_jerk_exposure_s"] for r in rows if r["d_jerk_exposure_s"] is not None]
        case_summary[f"{case}|{condition}"] = {
            "n": len(rows),
            "mean_d_jerk": round(statistics.fmean(values), 4) if values else None,
        }

    report = {
        "schema": "metric-confound-audit-v1",
        "runs_paired": len(by_case),
        "runs_valid": len(valid),
        "runs_invalid": len(by_case) - len(valid),
        "runs_unpaired": len(unpaired),
        "spearman_min_rss_vs_progress": None if rho is None else round(rho, 4),
        "condition_means": condition_means,
        "per_case_d_jerk": case_summary,
        "invalid_reasons": sorted({reason for row in by_case for reason in row["invalid"]}),
        "unpaired": unpaired,
        "records": by_case,
        "note": "0 token 审计：min RSS 若与自车进度秩相关为 1，则该指标排序的是自车速度而不是场景难度。",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"paired={report['runs_paired']} valid={report['runs_valid']} "
          f"invalid={report['runs_invalid']} unpaired={report['runs_unpaired']}")
    print(f"spearman(min RSS rank, ego progress rank) = {report['spearman_min_rss_vs_progress']}")
    print(f"{'case|condition':44s} {'n':>3s} {'mean d_jerk':>12s}")
    for key, entry in case_summary.items():
        value = "—" if entry["mean_d_jerk"] is None else f"{entry['mean_d_jerk']:+.3f}"
        print(f"{key:44s} {entry['n']:3d} {value:>12s}")
    print("AUDIT:", args.out)


if __name__ == "__main__":
    main()
