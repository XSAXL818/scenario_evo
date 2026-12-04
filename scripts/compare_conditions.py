"""条件间比较：精确置换检验 + 效应方向，适用于小样本。

用法：
  python -X utf8 scripts/compare_conditions.py --matrix outputs/matrix_v1/matrix.json \
      --a online_full --b online_none --metric min_rss_margin_m

说明：样本量小时不假装有统计功效。脚本报告
- 两组均值差与方向；
- 精确置换检验的双侧 p 值（枚举全部组合，不依赖分布假设）；
- 在当前两组样本量下可达到的最小 p 值，低于它就不可能被观察到。
"""
import argparse
import itertools
import json
from pathlib import Path


MIN_PROGRESS_M = 5.0  # below this the ego effectively never moved; see EXPERIMENT_LEDGER L4.2


def motion_ok(run, min_progress=None):
    """A run is usable only if the ego actually travelled (the metric tracks that)."""
    limit = MIN_PROGRESS_M if min_progress is None else min_progress
    progress = run.get("ego_progress_m")
    return isinstance(progress, (int, float)) and progress >= limit


def collect(matrix, condition, metric, min_progress=None):
    summary = (matrix.get("conditions") or {}).get(condition)
    if not summary:
        return []
    values = []
    for runs in summary["cases"].values():
        for run in runs:
            if run.get("status") != "ok" or not motion_ok(run, min_progress):
                continue
            value = run.get(metric)
            if isinstance(value, (int, float)):
                values.append(value)
    return values


def pool(matrices):
    """Merge several matrix reports; condition names stay separate per case pool."""
    pooled = {"conditions": {}}
    for matrix in matrices:
        for condition, summary in (matrix.get("conditions") or {}).items():
            target = pooled["conditions"].setdefault(condition, {"cases": {}})
            for case_id, runs in summary.get("cases", {}).items():
                target["cases"].setdefault(case_id, []).extend(runs)
    return pooled


def exact_permutation_p(a, b):
    """Two-sided exact permutation test on the difference of means."""
    pooled = list(a) + list(b)
    observed = abs(sum(a) / len(a) - sum(b) / len(b))
    count = total = 0
    for combination in itertools.combinations(range(len(pooled)), len(a)):
        picked = set(combination)
        group_a = [value for index, value in enumerate(pooled) if index in picked]
        group_b = [value for index, value in enumerate(pooled) if index not in picked]
        statistic = abs(sum(group_a) / len(group_a) - sum(group_b) / len(group_b))
        total += 1
        if statistic >= observed - 1e-12:
            count += 1
    return count / total, total


def paired_values(matrix, condition, metric):
    """Map (case_id, repeat) to the metric, so runs can be compared pairwise."""
    summary = (matrix.get("conditions") or {}).get(condition) or {}
    pairs = {}
    for case_id, runs in summary.get("cases", {}).items():
        for run in runs:
            if run.get("status") != "ok":
                continue
            value = run.get(metric)
            if isinstance(value, (int, float)):
                pairs[(case_id, run.get("run"))] = value
    return pairs


def paired_signflip_p(differences):
    """Two-sided paired sign-flip permutation test on the mean difference."""
    observed = abs(sum(differences) / len(differences))
    count = total = 0
    for flips in itertools.product((1, -1), repeat=len(differences)):
        statistic = abs(sum(flip * value for flip, value in zip(flips, differences)) / len(differences))
        total += 1
        if statistic >= observed - 1e-12:
            count += 1
    return count / total, total



def case_level_means(matrix, condition, metric):
    """Per-case mean, because the run is a repeat and the case is the independent unit."""
    summary = (matrix.get("conditions") or {}).get(condition) or {}
    means = {}
    for case_id, runs in summary.get("cases", {}).items():
        values = [run.get(metric) for run in runs
                  if run.get("status") == "ok" and motion_ok(run)
                  and isinstance(run.get(metric), (int, float))]
        if values:
            means[case_id] = {"n": len(values), "mean": sum(values) / len(values)}
    return means


def pseudo_replication_guard(matrix):
    """Refuse to hand out a p-value that is really a repeat count.

    A pooled matrix can carry ten runs of `online_monotone` that are only two cases repeated
    five times each. The exact test then reports a perfectly legal-looking p, so the unit of
    analysis has to be asserted instead of assumed.
    """
    counts = {}
    for condition, summary in (matrix.get("conditions") or {}).items():
        for case_id, runs in (summary or {}).get("cases", {}).items():
            counts[(condition, case_id)] = len(runs)
    per_condition = {}
    for (condition, _case), repeats in counts.items():
        per_condition.setdefault(condition, []).append(repeats)
    report = {}
    for condition, repeats in per_condition.items():
        report[condition] = {"cases": len(repeats), "runs": sum(repeats),
                             "max_repeats_per_case": max(repeats)}
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="append", required=True,
                        help="可重复传入多个 matrix.json，条件会合并")
    parser.add_argument("--a", required=True)
    parser.add_argument("--b", required=True)
    parser.add_argument("--metric", action="append", default=None)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--by-case", dest="by_case", action="store_true",
        help="以案例为独立单位（案例内重复先平均，再做符号翻转）；多个重复不能当独立样本")
    parser.add_argument("--paired", action="store_true",
                        help="按 (案例, 重复序号) 配对比较，做配对符号翻转检验")
    args = parser.parse_args()
    matrices = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.matrix]
    matrix = pool(matrices) if len(matrices) > 1 else matrices[0]
    metrics = args.metric or ["min_rss_margin_m", "rss_violation_exposure_s",
                              "jerk_exposure_s", "ego_progress_m", "min_ttc_s"]
    report = {"schema": "condition-comparison-v1", "matrices": args.matrix,
              "a": args.a, "b": args.b, "tests": {}}
    for metric in metrics:
        values_a = collect(matrix, args.a, metric)
        values_b = collect(matrix, args.b, metric)
        guard = {k: v for k, v in pseudo_replication_guard(matrix).items()
                 if k in (args.a, args.b)}
        case_means_a = case_level_means(matrix, args.a, metric)
        case_means_b = case_level_means(matrix, args.b, metric)
        shared_cases = sorted(set(case_means_a) & set(case_means_b))
        if args.by_case:
            # The independent unit is the case. Runs inside a case are repeats, so averaging
            # them first is the only way the sign-flip test measures a treatment effect.
            if len(shared_cases) < 2:
                report["tests"][metric] = {"status": "insufficient_cases",
                                           "cases": len(shared_cases)}
                continue
            differences = [case_means_a[c]["mean"] - case_means_b[c]["mean"] for c in shared_cases]
            p, combinations = paired_signflip_p(differences)
            report["tests"][metric] = {
                "status": "ok", "mode": "by_case", "cases": len(shared_cases),
                "case_differences": {c: round(case_means_a[c]["mean"] - case_means_b[c]["mean"], 4)
                                     for c in shared_cases},
                "mean_difference": sum(differences) / len(differences),
                "negative_cases": sum(1 for value in differences if value < 0),
                "p_two_sided_signflip": p, "combinations": combinations,
                "smallest_attainable_p": 2 / combinations,
                "note": "独立单位是案例；案例内重复已先平均。n=2 时最小可达 p=0.5。",
            }
            continue
        if args.paired:
            # Pairing by run index would compare unrelated repeats and call the difference a
            # treatment effect. Refuse unless a shared seed actually exists in the manifest.
            report["tests"][metric] = {
                "status": "refused_false_pairing",
                "reason": "运行之间没有共享种子，按 (案例, 序号) 配对测的是运行间噪声，不是处理效应；"
                          "请改用 --by-case（案例级）或非配对精确检验。",
                "guard": guard,
            }
            continue
        if len(values_a) < 2 or len(values_b) < 2:
            report["tests"][metric] = {"status": "insufficient_samples",
                                       "n_a": len(values_a), "n_b": len(values_b)}
            continue
        p, combinations = exact_permutation_p(values_a, values_b)
        mean_a, mean_b = sum(values_a) / len(values_a), sum(values_b) / len(values_b)
        smallest = 2 / combinations if len(values_a) == len(values_b) else 1 / combinations
        report["tests"][metric] = {
            "status": "ok", "n_a": len(values_a), "n_b": len(values_b),
            "mean_a": mean_a, "mean_b": mean_b, "difference_a_minus_b": mean_a - mean_b,
            "p_two_sided_exact": p, "combinations": combinations,
            "smallest_attainable_p": smallest,
            "separated": p <= smallest + 1e-12,
            "guard": guard,
            "warning": ("运行数不是独立样本数：多个重复来自同一案例，"
                        "此 p 值只能当描述性参考，不能作为显著性证据。"
                        if any(entry["max_repeats_per_case"] > 1 for entry in guard.values())
                        else None),
            "values_a": values_a, "values_b": values_b,
        }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for metric, test in report["tests"].items():
        if test.get("status") != "ok":
            print(f"{metric}: 样本不足 ({test.get('pairs', test.get('n_a'))})")
            continue
        if test.get("mode") == "paired":
            print(f"{metric}: 配对 n={test['pairs']} 平均差={test['mean_difference']:+.3f} "
                  f"负向对数={test['negative_pairs']} p={test['p_two_sided_paired']:.4f} "
                  f"(min attainable {test['smallest_attainable_p']:.4f})")
            continue
        if test.get("status") != "ok" or "mean_a" not in test:
            print(f"{metric}: status={test.get('status')} {test.get('note') or test.get('reason') or ''}")
            continue
        print(f"{metric}: {args.a}={test['mean_a']:.3f} vs {args.b}={test['mean_b']:.3f} "
              f"diff={test['difference_a_minus_b']:+.3f} p={test['p_two_sided_exact']:.4f} "
              f"(min attainable {test['smallest_attainable_p']:.4f}) separated={test['separated']}")


if __name__ == "__main__":
    main()
