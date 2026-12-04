"""物理离散度：用已落盘的重复运行度量"位级复现不可得"，不需要再跑一次审计。

被测条件是确定性的（rule / 固定 seed 的 random / cooperate），所以同一格的重复运行本应得到
同一轨迹。case_hash 覆盖已执行的决策流，因此同格内 case_hash 不同即说明在线窗口内已分叉。

用法：
  python -X utf8 scripts/physics_dispersion.py --out outputs/physics_dispersion.json
"""
import argparse
import glob
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DETERMINISTIC = ("rule", "random", "cooperate")
DEFAULT_GLOBS = (
    "outputs/matrix_*/rule/*/run_0*",
    "outputs/matrix_*/random/*/run_0*",
    "outputs/cooperative_baseline/*",
    "outputs/rule_news/*",
    "outputs/random_news/*",
)


def iter_runs(patterns):
    seen = set()
    for pattern in patterns:
        for match in sorted(glob.glob(str(ROOT / pattern))):
            result = Path(match) / "cases" / "online_case" / "result.json"
            manifest = Path(match) / "manifest.json"
            if not result.is_file() or not manifest.is_file() or result in seen:
                continue
            seen.add(result)
            yield Path(match), result, manifest


def metrics_of(result_path):
    data = json.loads(result_path.read_text(encoding="utf-8"))
    performance = (data.get("performance") or {}).get("online_phase") or {}
    safety = performance.get("safety") or {}
    comfort = performance.get("comfort") or {}
    return {
        "min_rss_margin_m": safety.get("min_rss_margin_m"),
        "jerk_exposure_s": comfort.get("jerk_exposure_s"),
        "ego_progress_m": (data.get("periodic") or {}).get("ego_progress_after_gate_m"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "physics_dispersion.json")
    parser.add_argument("--glob", action="append", default=[])
    args = parser.parse_args()

    groups = {}
    for run_dir, result_path, manifest_path in iter_runs(tuple(args.glob) or DEFAULT_GLOBS):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        mode = manifest.get("mode")
        if mode not in DETERMINISTIC:
            continue
        # Group by the case's own hash, not by directory depth: an output tree without a run_NN
        # level lumps every case into one group and makes the range meaningless.
        case_hash = str(manifest.get("source_case_hash"))[:12]
        label = f"{case_hash}|{mode}"
        entry = groups.setdefault(label, {"mode": mode, "hashes": [], "metrics": []})
        entry["hashes"].append(manifest.get("case_hash"))
        entry["metrics"].append(metrics_of(result_path))

    report = {"schema": "physics-dispersion-v1", "groups": {}, "note":
              "case_hash 覆盖已执行决策流，因此'哈希不同'是可观测分叉，不等于浮点漂移量；"
              "只在确定性策略上解释为物理离散度。"}
    for label, entry in sorted(groups.items()):
        if len(entry["hashes"]) < 2:
            continue
        distinct = len(set(entry["hashes"]))
        ranges = {}
        for key in ("min_rss_margin_m", "jerk_exposure_s", "ego_progress_m"):
            values = [m[key] for m in entry["metrics"] if isinstance(m.get(key), (int, float))]
            ranges[key] = {"n": len(values),
                           "min": round(min(values), 4) if values else None,
                           "max": round(max(values), 4) if values else None,
                           "range": round(max(values) - min(values), 4) if values else None,
                           "sd": round(statistics.pstdev(values), 4) if len(values) > 1 else None}
        report["groups"][label] = {"mode": entry["mode"], "runs": len(entry["hashes"]),
                                   "distinct_case_hash": distinct,
                                   "reproducible": distinct == 1,
                                   "metric_ranges": ranges}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'group':44s} {'mode':10s} {'n':>2s} {'distinct':>8s} {'progress range':>15s}")
    for label, entry in report["groups"].items():
        progress = entry["metric_ranges"]["ego_progress_m"]["range"]
        print(f"{label:44s} {entry['mode']:10s} {entry['runs']:2d} "
              f"{entry['distinct_case_hash']:8d} {('—' if progress is None else f'{progress:.3f}'):>15s}")
    total = len(report["groups"])
    reproducible = sum(1 for e in report["groups"].values() if e["reproducible"])
    print(f"groups={total} bit-reproducible={reproducible} -> {args.out}")


if __name__ == "__main__":
    main()
