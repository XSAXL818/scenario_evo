"""规格 vs 磁盘一致性审计（E3 P1）。

矩阵是否跑全，目前没有任何断言：spec 声明但失败的格子被静默排除，磁盘上超出 spec 的条件/重复
又会被聚合 glob 一并吃进去。两者都会让"n 是多少"变成口头约定。

用法：
  python -X utf8 scripts/audit_spec_disk.py --out outputs/spec_disk_audit.json
退出码非 0 表示存在失败格（矩阵不能被完整引用）。
"""
import argparse
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = "run_"


def spec_cells(spec):
    cases = [case["id"] for case in spec.get("cases", [])]
    conditions = spec.get("conditions", [])
    repeats = int(spec.get("repeats", 1))
    return [(condition, case, index) for condition in conditions
            for case in cases for index in range(repeats)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--specs", default=str(ROOT / "specs"))
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "spec_disk_audit.json")
    args = parser.parse_args()

    report = {"schema": "spec-disk-audit-v1", "matrices": {}, "totals": {
        "expected": 0, "complete": 0, "failed": 0, "missing": 0,
        "undeclared_conditions": 0, "excess_runs": 0}}

    for spec_path in sorted(Path(args.specs).glob("*.json")):
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        if "conditions" not in spec or "cases" not in spec:
            continue
        out_dir = ROOT / "outputs" / spec_path.stem
        entry = {"spec": spec_path.name, "matrix_dir": str(out_dir.relative_to(ROOT)),
                 "expected": 0, "complete": [], "failed": [], "missing": [],
                 "undeclared_conditions": [], "excess_runs": []}
        if not out_dir.is_dir():
            entry["missing"].append("整个矩阵目录不存在")
            report["matrices"][spec_path.stem] = entry
            continue
        declared_conditions = set(spec.get("conditions", []))
        repeats = int(spec.get("repeats", 1))
        for condition, case, index in spec_cells(spec):
            entry["expected"] += 1
            cell = out_dir / condition / case / f"{RUN_DIR}{index:02d}"
            manifest = cell / "manifest.json"
            result = cell / "cases" / "online_case" / "result.json"
            label = f"{condition}/{case}/run_{index:02d}"
            if manifest.is_file():
                status = json.loads(manifest.read_text(encoding="utf-8"))
                if status.get("status") == "complete" and result.is_file():
                    entry["complete"].append(label)
                    continue
                entry["failed"].append({"cell": label, "status": status.get("status"),
                                        "error_type": status.get("error_type"),
                                        "error": str(status.get("error"))[:160]})
            else:
                entry["missing"].append(label)
        for condition_dir in sorted(path for path in out_dir.iterdir() if path.is_dir()):
            if condition_dir.name not in declared_conditions:
                entry["undeclared_conditions"].append(condition_dir.name)
            for case_dir in sorted(path for path in condition_dir.iterdir() if path.is_dir()):
                for run_dir in sorted(path for path in case_dir.iterdir() if path.is_dir()):
                    if not run_dir.name.startswith(RUN_DIR):
                        continue
                    suffix = run_dir.name[len(RUN_DIR):]
                    if suffix.isdigit() and int(suffix) >= repeats:
                        entry["excess_runs"].append(
                            f"{condition_dir.name}/{case_dir.name}/{run_dir.name}")
        totals = report["totals"]
        totals["expected"] += entry["expected"]
        totals["complete"] += len(entry["complete"])
        totals["failed"] += len(entry["failed"])
        totals["missing"] += len(entry["missing"])
        totals["undeclared_conditions"] += len(entry["undeclared_conditions"])
        totals["excess_runs"] += len(entry["excess_runs"])
        report["matrices"][spec_path.stem] = entry

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'matrix':26s} {'expect':>6s} {'ok':>4s} {'failed':>6s} {'missing':>7s} "
          f"{'undecl':>6s} {'excess':>6s}")
    for name, entry in report["matrices"].items():
        print(f"{name:26s} {entry['expected']:6d} {len(entry['complete']):4d} "
              f"{len(entry['failed']):6d} {len(entry['missing']):7d} "
              f"{len(entry['undeclared_conditions']):6d} {len(entry['excess_runs']):6d}")
    totals = report["totals"]
    print(f"TOTAL expected={totals['expected']} complete={totals['complete']} "
          f"failed={totals['failed']} missing={totals['missing']} "
          f"undeclared={totals['undeclared_conditions']} excess={totals['excess_runs']}")
    print("AUDIT:", args.out)
    raise SystemExit(0 if not (totals["failed"] or totals["missing"]) else 1)


if __name__ == "__main__":
    main()
