"""为每个案例生成"合作基线"参考运行，供相对退化比较使用。

用法：
  python -X utf8 scripts/cooperative_baseline.py --case <a>.json --case <b>.json \
      --out outputs/cooperative_baseline --interval 1 --duration 8

合作基线 = 所有背景车立即以各自巡航速度放行、不施加对抗时序。它是确定性策略、0 token。
任何比它更差的指标，才归因于生成器的选择，而不是场景本身难。
"""
import argparse
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.bootstrap import activate

activate()
from scenario_evo.interaction import interaction_hash
from scenario_evo.suite_domain import validate_case
from scenario_evo.periodic_campaign import run_online


def extract_metrics(result_path):
    data = json.loads(result_path.read_text(encoding="utf-8"))
    performance = (data.get("performance") or {}).get("online_phase") or {}
    safety = performance.get("safety") or {}
    comfort = performance.get("comfort") or {}
    evaluation = data.get("failure_evaluation") or {}
    stagnation = data.get("stagnation") or {}
    return {
        "min_rss_margin_m": safety.get("min_rss_margin_m"),
        "min_ttc_s": safety.get("min_ttc_s"),
        "min_box_ttc_s": safety.get("min_box_ttc_s"),
        "jerk_exposure_s": comfort.get("jerk_exposure_s"),
        "jerk_exposure_fraction": comfort.get("jerk_exposure_fraction"),
        "rms_jerk_mps3": comfort.get("rms_jerk_mps3"),
        "max_abs_jerk_mps3": comfort.get("max_abs_jerk_mps3"),
        "lat_jerk_exposure_s": comfort.get("lat_jerk_exposure_s"),
        "ego_progress_m": (data.get("periodic") or {}).get("ego_progress_after_gate_m"),
        "severity": evaluation.get("severity"),
        "no_test_pressure": stagnation.get("no_test_pressure"),
        "any_collision": data.get("any_collision"),
        "valid": data.get("valid"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", action="append", required=True,
                        help="scenario 路径，可写成 <path>:<label>；label 必须与矩阵里的案例目录名一致"
                             "（例如 case_000002_orig / queue_000001）")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "cooperative_baseline")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=8.0)
    parser.add_argument("--start-mode", default="auto",
                        choices=["auto", "stopped", "events_complete"],
                        help="auto：相邻车道族用 events_complete，其余用 stopped")
    parser.add_argument("--reference", type=Path, default=None)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.reference or (args.out / "reference.json")
    # Merge into an existing reference so one case can be (re)generated at a time.
    references = {}
    if target.is_file():
        references = json.loads(target.read_text(encoding="utf-8")).get("cases") or {}
    for spec in args.case:
        raw, _, label = spec.rpartition(":")
        if not raw:
            raw, label = spec, ""
        case_path = Path(raw)
        if not label:
            # <collection>_<case>. The old default used the "cases" directory name, so every
            # collection produced the same label and quietly overwrote the previous entry.
            collection = case_path.parent.parent.parent.name
            label = f"{collection}_{case_path.parent.name}"
        start_mode = args.start_mode
        if start_mode == "auto":
            family = json.loads(case_path.read_text(encoding="utf-8"))["recipe"]["family"]
            start_mode = "events_complete" if family in ("cutin_online", "queue_occupy") else "stopped"
        run_out = args.out / label
        if run_out.exists():
            manifest = run_out / "manifest.json"
            if not manifest.is_file():
                raise SystemExit(f"{label}: 目录已存在但没有 manifest.json，无法确认它属于哪个案例")
            recorded = json.loads(manifest.read_text(encoding="utf-8")).get("source_case_hash")
            raw = json.loads(case_path.read_text(encoding="utf-8"))
            expected = interaction_hash(validate_case(raw))
            if recorded != expected:
                raise SystemExit(
                    f"{label}: 已存在目录属于另一个案例（hash {str(recorded)[:12]} != "
                    f"{expected[:12]}），拒绝用旧指标覆盖新路径")
            print(f"skip {label}: already present and hash-verified")
        else:
            run_args = types.SimpleNamespace(
                case=case_path, out=run_out, mode="cooperate", interval=args.interval,
                duration=args.duration, task="safety", max_requests=40, max_tokens=10**9,
                output_tokens=1024, reasoning_effort="auto", wall_budget=900, record=False,
                start_mode=start_mode, feedback="full", objective="degrade",
                temperature=None, seed=0, rule="none")
            run_online(run_args)
        result_path = run_out / "cases" / "online_case" / "result.json"
        if not result_path.is_file():
            print(f"FAILED {label}: no result.json")
            continue
        manifest = run_out / "manifest.json"
        source_hash = (json.loads(manifest.read_text(encoding="utf-8")).get("source_case_hash")
                       if manifest.is_file() else None)
        references[label] = {"case": str(case_path), "start_mode": start_mode,
                             "source_case_hash": source_hash,
                             "metrics": extract_metrics(result_path)}
        print(f"done {label}: severity={references[label]['metrics']['severity']} "
              f"min_rss={references[label]['metrics']['min_rss_margin_m']}")
    target.write_text(json.dumps({"schema": "cooperative-reference-v1", "cases": references},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print("REFERENCE:", target)


if __name__ == "__main__":
    main()
