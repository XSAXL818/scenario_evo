"""案例准入筛选：跑一次确定性规则条件，判断周期起点是否可达，并给出阻塞原因。

用法：
  python -X utf8 scripts/screen_case.py --case outputs/experiment_cases/cases/case_000001/scenario.json
  python -X utf8 scripts/screen_case.py --case a.json --case b.json --out outputs/screens

不可达的案例不应进入付费的 LLM 实验——否则会产出无决策的空结果并浪费预算。
只跑规则条件，0 次模型调用。
"""
import argparse
import json
import shutil
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.bootstrap import activate
from scenario_evo.interaction import interaction_hash
from scenario_evo.suite_domain import validate_case

activate()  # same vendor/PATH setup campaign.py performs before importing the runtime
from scenario_evo.periodic_campaign import run_online


def screen(case_path, work_root, interval=1.0, duration=8.0, task="safety", start_mode="stopped"):
    case_path = Path(case_path)
    label = case_path.parent.parent.name + "_" + case_path.parent.name
    out = Path(work_root) / label
    if out.exists():
        shutil.rmtree(out)
    args = types.SimpleNamespace(
        case=case_path, out=out, mode="rule", interval=interval, duration=duration,
        task=task, max_requests=40, max_tokens=10**9, output_tokens=1024,
        reasoning_effort="auto", wall_budget=600, record=False, start_mode=start_mode,
        feedback="full", objective="degrade", temperature=None, seed=0)
    raw = json.loads(Path(case_path).read_text(encoding="utf-8"))
    report = {"case": str(case_path), "reachable": False, "reason": None,
              "scheduled_start_s": None, "decisions": 0, "stop_reason": None,
              "content_hash": interaction_hash(validate_case(raw)),
              "start_mode": start_mode, "interval": interval, "duration": duration}
    try:
        run_online(args)
        report["reachable"] = True
    except Exception as exc:  # noqa: BLE001 - the screen reports any failure verbatim
        report["reason"] = f"{type(exc).__name__}: {exc}"
    manifest = out / "manifest.json"
    if manifest.is_file():
        status = json.loads(manifest.read_text(encoding="utf-8"))
        report["stop_reason"] = status.get("stop_reason")
        report["decisions_applied"] = status.get("decisions_applied")
    result = out / "cases" / "online_case" / "result.json"
    if result.is_file():
        data = json.loads(result.read_text(encoding="utf-8"))
        periodic = data.get("periodic") or {}
        report["scheduled_start_s"] = periodic.get("scheduled_start_s")
        report["decisions"] = len(periodic.get("decisions") or [])
        report["stop_reason"] = periodic.get("stop_reason") or report["stop_reason"]
        report["ego_progress_m"] = periodic.get("ego_progress_after_gate_m")
        # Longitudinal offsets at takeover come from the trace: the decision-state vehicles only
        # carry x/y/yaw. A car behind the ego (negative) cannot be a cut-in target, and merging
        # from behind would drive into the stopped ego.
        start_s = periodic.get("scheduled_start_s")
        trace = data.get("trace") or []
        row = next((item for item in trace if start_s is not None
                    and item["time_s"] >= start_s - 1e-6), None)
        if row:
            report["actor_longitudinal_at_gate_m"] = {
                actor: value["longitudinal_m"]
                for actor, value in (row.get("actors") or {}).items()}
        # Which role did the ego hit? A collision with an adjacent-lane car usually means the
        # route curves and that lane converges into the ego's path.
        counterparts = []
        for item in (data.get("collision_events") or []):
            counterparts.append(item.get("other_role_id") or item.get("other_type"))
        for item in (data.get("background_collision_events") or []):
            counterparts.append("npc:" + str(item.get("actor_role_id")) + " -> " +
                                str(item.get("other_role_id") or item.get("other_type")))
        if counterparts:
            report["collision_counterparts"] = counterparts
        stagnation = data.get("stagnation") or {}
        report["no_test_pressure"] = stagnation.get("no_test_pressure")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", action="append", required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "screens")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=8.0)
    parser.add_argument("--start-mode", default="stopped", choices=["stopped", "events_complete"])
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    reports = [screen(path, args.out, args.interval, args.duration, start_mode=args.start_mode)
               for path in args.case]
    for report in reports:
        state = "REACHABLE" if report["reachable"] else "UNREACHABLE"
        print(f"{state:12s} {report['case']}")
        print(f"             start={report.get('scheduled_start_s')} decisions={report.get('decisions')} "
              f"stop={report.get('stop_reason')} progress={report.get('ego_progress_m')} "
              f"no_pressure={report.get('no_test_pressure')}")
        offsets = report.get("actor_longitudinal_at_gate_m")
        if offsets:
            print("             longitudinal_at_gate: " + ", ".join(
                f"{actor}={value:+.2f}m" for actor, value in offsets.items()))
        if report.get("collision_counterparts"):
            print("             collisions: " + "; ".join(report["collision_counterparts"]))
        if report["reason"]:
            print(f"             reason: {report['reason']}")
    target = args.report or (args.out / "screen_report.json")
    target.write_text(json.dumps({"schema": "case-screen-v1", "reports": reports},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print("SCREEN:", target)


if __name__ == "__main__":
    main()
