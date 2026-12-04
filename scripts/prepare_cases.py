"""案例准备流水线：生成 → 可达性筛选 → 合作基线，全程 0 token。

这是"派活"的自动化：面板每轮提出需要新案例时，用这一条命令把案例推到"可直接跑条件"的状态。

用法：
  python -X utf8 scripts/prepare_cases.py --family brake_then_merge --count 4 --seed 71 \
      --collection outputs/experiment_cases_btm2 --out outputs/prepared_btm2.json
"""
import argparse
import json
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PY = sys.executable

EVENTS_COMPLETE_FAMILIES = ("cutin_online", "queue_occupy")


def run_child(args, label):
    proc = subprocess.run([PY, "-X", "utf8"] + args, cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (proc.stdout or "").strip().splitlines()[-1:] or [""]
    print(f"  [{label}] exit={proc.returncode} {tail[0][:120]}")
    return proc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--family", required=True)
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--collection", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=8.0)
    parser.add_argument("--skip-baseline", action="store_true")
    args = parser.parse_args()

    collection = ROOT / args.collection
    print(f"generate {args.count} x {args.family} -> {collection}")
    run_child(["campaign.py", "generate", "--compile-only", "--count", str(args.count),
               "--families", args.family, "--seed", str(args.seed),
               "--out", str(collection)], "generate")

    cases = sorted(collection.glob("cases/*/scenario.json"))
    if not cases:
        raise SystemExit("生成失败：没有 scenario.json")
    start_mode = "events_complete" if args.family in EVENTS_COMPLETE_FAMILIES else "stopped"

    print(f"screen {len(cases)} case(s) with start_mode={start_mode}")
    screen_args = ["scripts/screen_case.py"]
    for case in cases:
        screen_args += ["--case", str(case)]
    screen_args += ["--out", str(collection / "screens"), "--start-mode", start_mode]
    run_child(screen_args, "screen")
    report_path = collection / "screens" / "screen_report.json"
    reports = {}
    if report_path.is_file():
        reports = {Path(item["case"]).parent.name: item
                   for item in json.loads(report_path.read_text(encoding="utf-8"))["reports"]}

    reachable = [case for case in cases
                 if reports.get(case.parent.name, {}).get("reachable")]
    print(f"reachable {len(reachable)}/{len(cases)}")

    baselines = {}
    if reachable and not args.skip_baseline:
        print("build cooperative baselines (0 token)")
        base_args = ["scripts/cooperative_baseline.py"]
        for case in reachable:
            label = f"{collection.name}_{case.parent.name}"
            base_args += ["--case", f"{case}:{label}"]
        base_args += ["--out", str(ROOT / "outputs" / "cooperative_baseline"),
                      "--interval", str(args.interval), "--duration", str(args.duration)]
        run_child(base_args, "baseline")
        reference = ROOT / "outputs" / "cooperative_baseline" / "reference.json"
        if reference.is_file():
            cases_map = json.loads(reference.read_text(encoding="utf-8"))["cases"]
            for case in reachable:
                label = f"{collection.name}_{case.parent.name}"
                if label in cases_map:
                    baselines[case.parent.name] = cases_map[label]["metrics"]

    summary = {
        "schema": "prepared-cases-v1",
        "family": args.family, "seed": args.seed, "collection": args.collection,
        "start_mode": start_mode, "interval": args.interval, "duration": args.duration,
        "generated": [str(c.relative_to(ROOT)) for c in cases],
        "reachable": [c.parent.name for c in reachable],
        "unreachable": {c.parent.name: reports.get(c.parent.name, {}).get("reason")
                        for c in cases if c not in reachable},
        "baseline_labels": {case.parent.name: f"{collection.name}_{case.parent.name}"
                            for case in reachable},
        "baselines": baselines,
        "note": "0 token 流水线；合作基线标签 = <集合名>_<案例目录名>，矩阵 spec 的 case id 应与之对齐。",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"reachable={len(reachable)} baselines={len(baselines)} -> {args.out}")


if __name__ == "__main__":
    main()
