"""身份一致性校验：每个运行与它所用的合作基线必须是同一个案例（按内容哈希，不按目录名）。

这是 E3 在 25/25 记录上做过的检查的自动化版本。目录名是人手写的标签，把 spec 的 case id
写错指向另一个场景时，退化计算会拿错族的基线而不报错——只有哈希能拦。

用法：
  python -X utf8 scripts/verify_identity.py --out outputs/identity_check.json
退出码非 0 表示存在身份不一致或被引用的基线缺失。
"""
import argparse
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GLOBS = (
    "outputs/matrix_*/*/*/run_0*",
    "outputs/rule_news/*",
    "outputs/random_news/*",
    "outputs/cooperative_baseline/*",
)


def baseline_hashes():
    """label -> source_case_hash, taken from each baseline run's own manifest."""
    table = {}
    base = ROOT / "outputs" / "cooperative_baseline"
    if not base.is_dir():
        return table
    for manifest in base.glob("*/manifest.json"):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        table[manifest.parent.name] = data.get("source_case_hash")
    return table


def reference_labels():
    path = ROOT / "outputs" / "cooperative_baseline" / "reference.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("cases") or {}



def resolve_label(run_dir, labels):
    """Find which baseline label this run belongs to.

    A substring test is wrong: `case_000003` is a substring of
    `experiment_cases_cutin2_case_000003`, so the loose version matched every renamed collection
    against whichever baseline happened to share the short name. Only an exact component match,
    or a component ending in "_<label>", counts; the longest such label wins.
    """
    best = None
    for part in run_dir.parts:
        for name in labels:
            if not name:
                continue
            if part == name or part.endswith("_" + name):
                if best is None or len(name) > len(best):
                    best = name
    return best

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "identity_check.json")
    parser.add_argument("--glob", action="append", default=[])
    args = parser.parse_args()
    hashes = baseline_hashes()
    labels = reference_labels()

    checked, mismatched, orphaned = [], [], []
    seen = set()
    for pattern in (tuple(args.glob) or DEFAULT_GLOBS):
        for match in sorted(glob.glob(str(ROOT / pattern))):
            manifest = Path(match) / "manifest.json"
            if not manifest.is_file() or manifest in seen:
                continue
            seen.add(manifest)
            data = json.loads(manifest.read_text(encoding="utf-8"))
            run_hash = data.get("source_case_hash")
            label = resolve_label(Path(match), labels)
            record = {"run": str(Path(match).relative_to(ROOT)), "label": label,
                      "run_hash": run_hash,
                      "baseline_hash": hashes.get(label) if label else None}
            checked.append(record)
            if label is None:
                orphaned.append(record)
            elif record["baseline_hash"] != run_hash:
                mismatched.append(record)

    report = {"schema": "identity-check-v1",
              "checked": len(checked), "matched": len(checked) - len(mismatched) - len(orphaned),
              "mismatched": mismatched, "no_baseline_label": orphaned,
              "baseline_labels": sorted(labels),
              "note": "匹配键是案例内容哈希，不是目录名；mismatched 非空即表示有运行与基线不是同一案例。"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"checked={report['checked']} matched={report['matched']} "
          f"mismatched={len(mismatched)} without_label={len(orphaned)}")
    for item in mismatched[:5]:
        print(f"  MISMATCH {item['run']} label={item['label']} "
              f"run={str(item['run_hash'])[:12]} baseline={str(item['baseline_hash'])[:12]}")
    if mismatched:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
