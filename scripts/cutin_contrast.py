"""相邻车道族的单位里程比值对照：自动收集全部可用案例，不做硬编码切片。

独立单位是案例；被相对运动量护栏拒绝的运行不参与；两臂各自与窗长匹配的合作基线比较。
"""
import importlib.util
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REFERENCE = ROOT / "outputs" / "cooperative_baseline" / "reference.json"
MIN_FRACTION = 0.25
CUTIN_PREFIX = "experiment_cases_cutin"


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compare = load("cc", "scripts/compare_conditions.py")


def window_metrics(rows, start_s):
    selected = [row for row in rows if row["time_s"] >= start_s - 1e-6]
    if len(selected) < 2:
        return {}
    duration = selected[-1]["time_s"] - selected[0]["time_s"]
    weighted = 0.0
    seen = 0
    for left, right in zip(selected, selected[1:]):
        step = right["time_s"] - left["time_s"]
        jerk = (left.get("performance") or {}).get("jerk_lon_mps3")
        if isinstance(jerk, (int, float)):
            seen += 1
            weighted += jerk * jerk * step
    if not seen or duration <= 0:
        return {}
    return {"rms_jerk_mps3": math.sqrt(weighted / duration), "observed_s": duration}


def ratios_for(root_name, reference):
    ratios, rejected = {}, []
    root = ROOT / root_name
    if not root.is_dir():
        return ratios, rejected
    for directory in sorted(p for p in root.iterdir() if p.is_dir()):
        if not directory.name.startswith(CUTIN_PREFIX):
            continue
        base_entry = reference.get(directory.name)
        if not base_entry:
            rejected.append((directory.name, "无匹配基线"))
            continue
        base = base_entry["metrics"]
        result = directory / "cases" / "online_case" / "result.json"
        if not result.is_file():
            rejected.append((directory.name, "结果缺失"))
            continue
        data = json.loads(result.read_text(encoding="utf-8"))
        periodic = data.get("periodic") or {}
        start_s = (periodic.get("reference_state") or {}).get("time_s")
        trace = data.get("trace") or []
        if start_s is None or not trace:
            rejected.append((directory.name, "无 trace"))
            continue
        metrics = window_metrics(trace, start_s)
        progress = periodic.get("ego_progress_after_gate_m") or 0.0
        base_progress = base.get("ego_progress_m") or 0.0
        if progress < max(1.0, MIN_FRACTION * base_progress) or progress <= 0.5 or base_progress <= 0.5:
            rejected.append((directory.name, f"运动量不足 {progress:.2f} m"))
            continue
        ratio = (metrics["rms_jerk_mps3"] / progress) / (base["rms_jerk_mps3"] / base_progress)
        ratios[directory.name] = round(ratio, 4)
    return ratios, rejected


def main():
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))["cases"]
    rule, rule_rejected = ratios_for("outputs/rule_news", reference)
    random, random_rejected = ratios_for("outputs/random_news", reference)
    shared = sorted(set(rule) & set(random))
    a = [rule[case] for case in shared]
    b = [random[case] for case in shared]
    separated = all(x > y for x in a for y in b)
    p, combinations = compare.exact_permutation_p(a, b)
    smallest = 2 / combinations if len(a) == len(b) else 1 / combinations

    print(f"{'case':46s} {'rule':>7s} {'random':>7s}")
    for case in shared:
        print(f"{case:46s} {rule[case]:7.3f} {random[case]:7.3f}")
    for case in sorted(set(rule) - set(random)):
        print(f"{case:46s} {rule[case]:7.3f}      —  (仅 rule 可用)")
    print(f"\nrule   n={len(a)} mean={statistics.mean(a):.3f} values={sorted(a)}")
    print(f"random n={len(b)} mean={statistics.mean(b):.3f} values={sorted(b)}")
    print(f"完全分离={separated}")
    print(f"精确置换 p={p:.4f}（组合数 {combinations}，最小可达 {smallest:.4f}）")
    if rule_rejected:
        print(f"rule 被拒: {rule_rejected}")
    if random_rejected:
        print(f"random 被拒: {random_rejected}")

    report = {"schema": "cutin-per-metre-contrast-v1", "family": "cutin_online",
              "unit": "case", "min_fraction_of_baseline": MIN_FRACTION,
              "rule": {"n": len(a), "values": sorted(a), "mean": round(statistics.mean(a), 4)},
              "random": {"n": len(b), "values": sorted(b), "mean": round(statistics.mean(b), 4)},
              "paired_cases": shared, "strictly_separated": separated,
              "p_two_sided_exact": p, "combinations": combinations,
              "smallest_attainable_p": smallest,
              "rule_rejected": rule_rejected, "random_rejected": random_rejected}
    out = ROOT / "outputs" / "cutin_per_metre_contrast.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT:", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
