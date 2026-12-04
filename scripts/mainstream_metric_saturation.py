"""主流指标饱和表：碰撞率与严重度在本设置下能否区分两臂。

领域主流评测用碰撞率与 Driving Score。若在本项目全部运行里碰撞恒为 0，则这些指标无法区分
对抗与合作条件——这正是本文改用代理指标、并进一步指出代理指标被运动量混淆的理由。
"""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GLOBS = (
    ("rule (0 token)", "outputs/rule_news/*"),
    ("random (0 token)", "outputs/random_news/*"),
    ("rule @4s", "outputs/disp4s/rule/*/*"),
    ("rule aggressive", "outputs/rule_aggr/*"),
    ("cooperate (0 token)", "outputs/cooperative_baseline/*"),
    ("adversarial pool", "outputs/matrix_pooled/*/*/run_0*"),
    ("adversarial v1-v4", "outputs/matrix_v[1-4]/*/*/run_0*"),
)
SEVERITY_ORDER = ["none", "comfort", "safety_envelope", "safety_critical", "collision"]


def collect(pattern):
    rows = []
    for match in sorted(ROOT.glob(pattern)):
        result = Path(match) / "cases" / "online_case" / "result.json"
        if not result.is_file():
            continue
        try:
            data = json.loads(result.read_text(encoding="utf-8"))
        except ValueError:
            continue
        evaluation = data.get("failure_evaluation") or {}
        periodic = data.get("periodic") or {}
        rows.append({
            "severity": evaluation.get("severity"),
            "valid": data.get("valid"),
            "progress": periodic.get("ego_progress_after_gate_m"),
            "collision": evaluation.get("severity") == "collision",
        })
    return rows


def main():
    print(f"{'arm':24s} {'n':>3s} {'collision':>9s} {'invalid':>8s} "
          f"{'severity (rank>=2)':>18s} {'true violation':>14s} {'progress mean':>13s}")
    summary = {}
    for label, pattern in GLOBS:
        rows = collect(pattern)
        if not rows:
            print(f"{label:24s}  —  no runs")
            continue
        collisions = sum(1 for row in rows if row["collision"])
        invalid = sum(1 for row in rows if row["valid"] is False)
        high = sum(1 for row in rows
                   if row["severity"] in SEVERITY_ORDER
                   and SEVERITY_ORDER.index(row["severity"]) >= 2)
        true_violation = sum(1 for row in rows
                             if row["severity"] in ("safety_critical", "collision"))
        progresses = [row["progress"] for row in rows if isinstance(row["progress"], (int, float))]
        print(f"{label:24s} {len(rows):3d} {collisions:9d} {invalid:8d} {high:18d} "
              f"{true_violation:14d} "
              f"{(statistics.mean(progresses) if progresses else float('nan')):13.2f}")
        summary[label] = {
            "n": len(rows), "collisions": collisions, "invalid": invalid,
            "severity_at_least_envelope": high, "true_violations": true_violation,
            "progress_mean": round(statistics.mean(progresses), 3) if progresses else None,
            "severity_histogram": {name: sum(1 for row in rows if row["severity"] == name)
                                   for name in SEVERITY_ORDER},
        }
    total_collisions = sum(item["collisions"] for item in summary.values())
    total_runs = sum(item["n"] for item in summary.values())
    print(f"\n合计 {total_runs} 次运行，碰撞 {total_collisions} 次。")
    if total_collisions == 0:
        print("→ 碰撞率在所有臂上恒为 0：领域主流指标在本设置下完全无法区分对抗与合作条件。")
    out = ROOT / "outputs" / "mainstream_metric_saturation.json"
    out.write_text(json.dumps({"schema": "mainstream-metric-saturation-v1",
                               "total_runs": total_runs,
                               "total_collisions": total_collisions,
                               "arms": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT:", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
