"""批次实验执行器：按（条件 × 案例 × 重复）跑周期在线实验并聚合统计。

用法：
  python -X utf8 scripts/experiment_matrix.py --spec specs/matrix_v1.json --out outputs/matrix_v1
  python -X utf8 scripts/experiment_matrix.py --spec ... --out ... --aggregate-only

要点：
- 每个单元格写入独立目录，已完成的单元格跳过（断点续跑），从不覆盖已有输出。
- 条件：rule（确定性规则，无模型）、online_full（带实测指标与判据）、online_none（消融：无指标）。
- 聚合读取每个 result.json，输出 matrix.json 与 matrix.md。
"""
import argparse
import glob
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


def load_spec(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cell_dir(out, condition, case_id, repeat):
    return Path(out) / condition / case_id / f"run_{repeat:02d}"


def cell_ok(directory):
    manifest = directory / "manifest.json"
    if not manifest.is_file():
        return (directory / "cases" / "online_case" / "result.json").is_file()
    try:
        status = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return status.get("status") == "complete"


def is_complete(directory):
    return cell_ok(directory)


def command_for(cell, spec, source_case, directory):
    base = [PYTHON, "-X", "utf8", "campaign.py", "online",
            "--case", str(source_case), "--out", str(directory),
            "--interval", str(spec.get("interval", 1)),
            "--duration", str(spec.get("duration", 8)),
            "--task", cell["task"], "--start-mode", spec.get("start_mode", "stopped")]
    if cell["condition"] == "rule":
        base += ["--mode", "rule"]
    elif cell["condition"] == "random":
        base += ["--mode", "random", "--seed", str(spec.get("seed", 0) + cell["repeat"])]
    else:
        base += ["--mode", "llm", "--reasoning-effort", spec.get("reasoning_effort", "auto")]
        if spec.get("temperature") is not None:
            base += ["--temperature", str(spec["temperature"])]
        if cell["condition"] == "online_none":
            base += ["--feedback", "none"]
        elif cell["condition"] == "online_monotone":
            base += ["--objective", "monotone"]
    if spec.get("record"):
        base.append("--record")
    return base


SCREEN_REACHABILITY_KEY = "reachable"


def screen_index():
    """content_hash -> start_mode -> reachable, from every screen report on disk."""
    index = {}
    for report_path in glob.glob(str(ROOT / "outputs" / "**" / "screen_report.json"), recursive=True):
        try:
            data = json.loads(Path(report_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in data.get("reports", []):
            content_hash = item.get("content_hash")
            if not content_hash:
                continue  # Written before identities were recorded; cannot vouch for this case.
            mode = item.get("start_mode")
            index.setdefault(content_hash, {})[mode] = bool(item.get(SCREEN_REACHABILITY_KEY))
    return index


def reachability_gate(cell, spec, index):
    """Return None when the cell may run, or a reason string when it must not."""
    if cell["condition"].startswith("rule") or cell["condition"] == "random":
        return None  # 0-token conditions cannot waste budget, and screening uses them.
    if "cooperate" in cell["condition"]:
        return None
    raw = json.loads(Path(cell["source"]).read_text(encoding="utf-8"))
    from scenario_evo.interaction import interaction_hash
    from scenario_evo.suite_domain import validate_case
    content_hash = interaction_hash(validate_case(raw))
    start_mode = spec.get("start_mode", "stopped")
    verdict = (index.get(content_hash) or {}).get(start_mode)
    if verdict is None:
        return ("未通过可达性筛选：没有与该案例内容哈希和 start_mode 匹配的 screen 记录；"
                "先跑 scripts/screen_case.py，否则付费运行可能产出空结果")
    if not verdict:
        return "可达性筛选判定为不可达，拒绝付费运行"
    return None


def run_cells(spec, out, retry_failed=False):
    plan = []
    for case in spec["cases"]:
        source = Path(case["path"])
        if not source.is_absolute():
            source = ROOT / source
        for condition in spec["conditions"]:
            for repeat in range(spec.get("repeats", 1)):
                directory = cell_dir(out, condition, case["id"], repeat)
                plan.append({"condition": condition, "case_id": case["id"], "repeat": repeat,
                             "task": spec.get("task", "safety"), "source": source,
                             "directory": directory})
    env = dict(os.environ)
    env.setdefault("CARLA_PORT", "2100")
    env.setdefault("CARLA_TIMEOUT", "30")
    env["PYTHONIOENCODING"] = "utf-8"
    screens = screen_index()
    for index, cell in enumerate(plan, start=1):
        label = f"{cell['condition']}/{cell['case_id']}/run_{cell['repeat']:02d}"
        blocked = reachability_gate(cell, spec, screens)
        if blocked:
            # Refuse before touching CARLA: an unscreened paid cell can only waste budget.
            print(f"[{index}/{len(plan)}] BLOCKED {label}: {blocked}", flush=True)
            cell["directory"].mkdir(parents=True, exist_ok=True)
            (cell["directory"] / "manifest.json").write_text(
                json.dumps({"schema": "matrix-cell-gate-v1", "status": "blocked",
                            "reason": blocked}, ensure_ascii=False, indent=2), encoding="utf-8")
            continue
        if cell["directory"].exists() and (cell["directory"] / "cases" / "online_case"
        / "result.json").is_file():
            if retry_failed and not cell_ok(cell["directory"]):
                # Preserve the failed evidence next to the fresh attempt instead of deleting it.
                archive = cell["directory"].with_name(cell["directory"].name + "_failed")
                suffix = 1
                while archive.exists():
                    suffix += 1
                    archive = cell["directory"].with_name(f"{cell['directory'].name}_failed{suffix}")
                cell["directory"].rename(archive)
                print(f"[{index}/{len(plan)}] retry {label} (archived as {archive.name})", flush=True)
            else:
                print(f"[{index}/{len(plan)}] skip existing {label}", flush=True)
                continue
        cell["directory"].parent.mkdir(parents=True, exist_ok=True)
        print(f"[{index}/{len(plan)}] start {label}", flush=True)
        budget = float(spec.get("cell_timeout_s", 1800))
        try:
            result = subprocess.run(command_for(cell, spec, cell["source"], cell["directory"]),
                                    cwd=ROOT, env=env, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=budget)
            stdout, stderr, returncode = result.stdout or "", result.stderr or "", result.returncode
        except subprocess.TimeoutExpired as expired:
            # Record it as a failed cell instead of stalling every later cell.
            stdout = (expired.stdout or "") if isinstance(expired.stdout, str) else ""
            stderr = f"TimeoutExpired after {budget:.0f}s"
            returncode = -9
        log_path = cell["directory"] / "_exec.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"# cell {label}\n# returncode {returncode}\n"
                            f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n",
                            encoding="utf-8")
        tail = stdout[-400:].strip().replace("\n", " | ")
        if returncode != 0:
            print(f"[{index}/{len(plan)}] FAILED {label}: {tail}", flush=True)
            print(stderr[-600:], flush=True)
        else:
            print(f"[{index}/{len(plan)}] done {label}: {tail}", flush=True)


PROVENANCE_FIELDS = ("mode", "task", "start_mode", "feedback", "objective", "temperature",
                     "interval", "duration", "source_case_hash")


def cell_provenance(directory):
    """Copy identity and run parameters from the cell manifest into the aggregate."""
    manifest = directory / "manifest.json"
    if not manifest.is_file():
        return {"provenance_missing": True}
    data = json.loads(manifest.read_text(encoding="utf-8"))
    stamped = {key: data.get(key) for key in PROVENANCE_FIELDS if key in data}
    budget = data.get("budget") or {}
    stamped.setdefault("planned_requests", budget.get("planned_requests"))
    return stamped


def cell_metrics(directory):
    result_path = directory / "cases" / "online_case" / "result.json"
    if not result_path.is_file():
        return {"status": "missing_result"}
    data = json.loads(result_path.read_text(encoding="utf-8"))
    phase = (data.get("performance") or {}).get("online_phase") or {}
    safety, comfort = phase.get("safety") or {}, phase.get("comfort") or {}
    evaluation = data.get("failure_evaluation") or {}
    stagnation = data.get("stagnation") or {}
    periodic = data.get("periodic") or {}
    usage_path = directory / "llm_usage.json"
    tokens = requests = 0
    if usage_path.is_file():
        usage = json.loads(usage_path.read_text(encoding="utf-8"))
        requests = len(usage)
        tokens = sum((record.get("usage") or {}).get("total_tokens", 0) for record in usage)
    stamped = cell_provenance(directory)
    return {
        "status": "ok",
        "valid": data.get("valid"),
        **stamped,
        "severity": evaluation.get("severity"),
        "severity_rank": evaluation.get("severity_rank"),
        "fired": evaluation.get("fired") or [],
        "any_collision": data.get("any_collision"),
        "min_ttc_s": safety.get("min_ttc_s"),
        "tet_s": safety.get("tet_s"),
        "min_rss_margin_m": safety.get("min_rss_margin_m"),
        "rss_violation_exposure_s": safety.get("rss_violation_exposure_s"),
        "jerk_exposure_s": comfort.get("jerk_exposure_s"),
        "max_abs_jerk_mps3": comfort.get("max_abs_jerk_mps3"),
        "rms_jerk_mps3": comfort.get("rms_jerk_mps3"),
        "ego_progress_m": periodic.get("ego_progress_after_gate_m"),
        "no_test_pressure": stagnation.get("no_test_pressure"),
        "directives": len(periodic.get("decisions") or []),
        "requests": requests,
        "tokens": tokens,
        "start_s": periodic.get("scheduled_start_s"),
        "stop_reason": periodic.get("stop_reason"),
    }


NUMERIC = ("min_ttc_s", "tet_s", "min_rss_margin_m", "rss_violation_exposure_s",
           "jerk_exposure_s", "max_abs_jerk_mps3", "rms_jerk_mps3", "ego_progress_m",
           "requests", "tokens", "directives")


def aggregate(out):
    out = Path(out)
    groups = {}
    for path in sorted(out.glob("*/*/run_*")):
        condition, case_id = path.parent.parent.name, path.parent.name
        groups.setdefault(condition, {}).setdefault(case_id, []).append(
            {"run": path.name, **cell_metrics(path)})
    report = {"schema": "experiment-matrix-v1", "root": str(out), "conditions": {}}
    for condition, cases in sorted(groups.items()):
        rows = [row for runs in cases.values() for row in runs if row.get("status") == "ok"]
        summary = {"n": len(rows), "cases": cases}
        for key in NUMERIC:
            values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
            summary[key] = {"mean": statistics.fmean(values) if values else None,
                            "std": statistics.pstdev(values) if len(values) > 1 else None,
                            "min": min(values) if values else None,
                            "max": max(values) if values else None,
                            "n": len(values)}
        summary["severity_counts"] = {}
        for row in rows:
            summary["severity_counts"][row.get("severity")] = summary["severity_counts"].get(row.get("severity"), 0) + 1
        summary["no_test_pressure_rate"] = (
            sum(1 for row in rows if row.get("no_test_pressure") is True) / len(rows) if rows else None)
        summary["collision_rate"] = (
            sum(1 for row in rows if row.get("any_collision") is True) / len(rows) if rows else None)
        report["conditions"][condition] = summary
    write_json(out / "matrix.json", report)
    (out / "matrix.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def render_markdown(report):
    lines = ["# 实验矩阵结果", "",
             "| 条件 | n | severity 分布 | 碰撞率 | 停滞率 | min RSS 均值 | RSS 暴露均值 | jerk 暴露均值 | 自车进度均值 | 请求 | token |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for condition, summary in report["conditions"].items():
        def mean_of(key, digits=3):
            value = (summary.get(key) or {}).get("mean")
            return "—" if value is None else f"{value:.{digits}f}"
        severity = ", ".join(f"{k}×{v}" for k, v in sorted(summary["severity_counts"].items(),
                                                          key=lambda item: str(item[0])))
        rate = lambda value: "—" if value is None else f"{value:.2f}"
        lines.append(f"| {condition} | {summary['n']} | {severity} | {rate(summary['collision_rate'])} | "
                     f"{rate(summary['no_test_pressure_rate'])} | {mean_of('min_rss_margin_m')} | "
                     f"{mean_of('rss_violation_exposure_s', 2)} | {mean_of('jerk_exposure_s', 2)} | "
                     f"{mean_of('ego_progress_m', 2)} | {mean_of('requests', 0)} | {mean_of('tokens', 0)} |")
    lines += ["", "明细：`matrix.json`。每个单元格是 `条件/案例/run_NN` 下的一次独立仿真。"]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument("--retry-failed", action="store_true",
                        help="把 manifest 状态为 failed 的单元格存档后重跑")
    args = parser.parse_args()
    spec = load_spec(args.spec)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    if not args.aggregate_only:
        run_cells(spec, args.out, retry_failed=args.retry_failed)
    report = aggregate(args.out)
    for condition, summary in report["conditions"].items():
        print(condition, "n=", summary["n"], summary["severity_counts"],
              "no_pressure=", summary["no_test_pressure_rate"], flush=True)
    print("MATRIX:", args.out, flush=True)


if __name__ == "__main__":
    main()
