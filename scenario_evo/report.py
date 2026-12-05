"""框架内建报告模块：统一产出缺陷卡片（defect_report）与三层带分母覆盖度报告（coverage_report）。

将原先散落在 scripts/ 下的 defect_report.py 与 coverage_report.py 收拢为框架核心模块，
并按 E4（评估专家）的评审要求补齐覆盖度分母与多样性统计：
1. L1 机制本体覆盖率（Mechanism Ontology Coverage）：
   分母 = ALL_FAMILIES (10 个场景族) × 3 类可解缺陷模式
          (decision_limited / actuation_limited / self_induced_unavoidable) = 30 个机制槽位；
2. L2 签名状态空间覆盖率与多样性（Signature Diversity & Entropy）：
   去除了冗余强相关的分箱，保留 (family, defect_class, required_ratio_bin, gap_bin) 4 元正交签名，
   计算 Shannon 熵 H 与 Chao1 物种丰富度外推，并附分箱阈值敏感性校验；
3. 严格按案例身份（content_hash）去重，优先保留带仿真真值（simulator_acceleration）的运行；
4. **统计口径隔离**：演示/回归副本目录（见 EXCLUDED_DATASET_DIRS）与无法归属场景族或
   缺陷签名的记录，不得计入 Shannon 熵、Chao1 与互异签名数——否则 family=null 的
   伪签名会虚增熵值并推高 singleton 计数，使 Chao1 系统性失真。这类记录单独列在
   `unattributed` 中，不做静默丢弃。
"""
import glob
import json
import math
from collections import Counter
from pathlib import Path

from .config import ROOT
from .suite_domain import ALL_FAMILIES
from .value import CRITERION_VERSION, PHYSICAL_LIMITS, classify_defect, evaluate_result

LIMIT = PHYSICAL_LIMITS["decel_mps2"]
GAP_BINS = (5.0, 10.0, 15.0, 20.0, 30.0)
ALT_GAP_BINS = (4.0, 8.0, 12.0, 16.0, 24.0)
DEFECT_CLASSES = ("decision_limited", "actuation_limited", "self_induced_unavoidable")

# 演示与回归副本目录：内容与正式搜索结果重复，且部分副本缺 recipe.family 与 content_hash。
# 混入会同时造成两件事：(a) valuable 重复计数；(b) family=null 的伪签名虚增熵与 Chao1。
EXCLUDED_DATASET_DIRS = ("rendered_demos", "gt_check", "regression_gt", "videos",
                         "knowledge_base")

# 正式实验数据集前缀：只有这些目录的结果进入论文统计。
# 历史探索目录（branch_*、periodic_*、cutin_map/probe/brake、repeat_* 等）的事件语义与
# 有效性判据随批次漂移（实测 178/619 次运行的 valid=False），混入会让分母口径不一致。
# 传 formal_only=False 可扫描全量，用于对照。
FORMAL_DATASET_PREFIXES = ("bench_cutin", "generated_", "search_", "bisect_cutout")


def bucket(value, edges):
    for edge in edges:
        if value < edge:
            return f"<{edge:g}"
    return f">={edges[-1]:g}"


def advise(verdict_class, value):
    required = value.get("required_decel_mps2")
    if verdict_class == "self_induced_unavoidable":
        return ("主车在危险发生前存在超速或跟车过近，将自身置于不可避状态；"
                "应增大常规跟车时距（≥1.0 s）或严格遵守路段限速。")
    if verdict_class == "decision_limited":
        req_txt = f"{required:.2f}" if isinstance(required, (int, float)) else "?"
        return (f"若在机动开始瞬间即以 {req_txt} m/s² 制动，可避免碰撞；"
                "说明主车对横向侵入的响应延迟过大或跟车距离不足。")
    if verdict_class == "actuation_limited":
        req_txt = f"{required:.2f}" if isinstance(required, (int, float)) else "?"
        return f"需要接近极限的制动（{req_txt} m/s²），可通过更早预判降低所需值。"
    return "无有效建议（场景本身不可解或数据不足）。"


def _resolve_case(result_path, data):
    """Locate the sibling or ancestor scenario JSON for a result.json file."""
    if isinstance(data.get("recipe"), dict) and data["recipe"].get("family"):
        return data
    probe = Path(result_path).parent
    for _ in range(4):
        candidate = probe / "scenario.json"
        if candidate.is_file():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        probe = probe.parent
    parts = Path(result_path).parts
    cell = parts[-4] if len(parts) >= 4 else None
    probe = Path(result_path).parent
    for _ in range(5):
        if cell:
            for candidate in (probe / "cases" / f"{cell}.json",
                              probe.parent / "cases" / f"{cell}.json"):
                if candidate.is_file():
                    try:
                        return json.loads(candidate.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        pass
        probe = probe.parent
    return {"dt": data.get("dt", 0.05)}


def _has_ground_truth(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    trace = data.get("trace") or []
    return 1 if trace and isinstance(trace[0].get("npc_accel_world"), dict) else 0


def signature(record, gap_edges=GAP_BINS, ratio_step=0.25):
    required = record.get("required")
    ratio = required / LIMIT if isinstance(required, (int, float)) else None
    steps = int(round(1.0 / ratio_step))
    if ratio is None:
        ratio_bin = "unknown"
    else:
        idx = int(min(steps, max(0, ratio // ratio_step)))
        lo_pct = int(round(idx * ratio_step * 100))
        hi_pct = int(round((idx + 1) * ratio_step * 100))
        ratio_bin = f"{lo_pct}-{hi_pct}%"
    gap = record.get("gap")
    return (
        record.get("family") or "?",
        record.get("opponent") or "?",
        record.get("defect_class") or "unknown",
        ratio_bin,
        bucket(gap, gap_edges) if isinstance(gap, (int, float)) else "unknown",
    )


def _shannon_entropy(counts):
    total = sum(counts)
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counts:
        if count > 0:
            p = count / total
            entropy -= p * math.log(p)
    return round(entropy, 4)


def _chao1_richness(counts):
    observed = sum(1 for c in counts if c > 0)
    f1 = sum(1 for c in counts if c == 1)
    f2 = sum(1 for c in counts if c == 2)
    if f2 > 0:
        est = observed + (f1 * f1) / (2.0 * f2)
    else:
        est = observed + (f1 * (f1 - 1)) / 2.0
    return round(est, 2)


def generate_reports(scan_root=None, defect_out=None, coverage_out=None, verbose=True,
                     formal_only=True):
    """Scan `scan_root` (defaults to outputs/) and write both defect and coverage reports."""
    base = Path(scan_root) if scan_root else (ROOT / "outputs")
    if not base.is_absolute():
        base = ROOT / base
    defect_target = Path(defect_out) if defect_out else (ROOT / "outputs" / "defect_report" / "defect_report.json")
    coverage_target = Path(coverage_out) if coverage_out else (ROOT / "outputs" / "coverage_report.json")
    if not defect_target.is_absolute():
        defect_target = ROOT / defect_target
    if not coverage_target.is_absolute():
        coverage_target = ROOT / coverage_target

    candidates = set(glob.glob(str(base / "**/cases/online_case/result.json"), recursive=True))
    candidates |= set(glob.glob(str(base / "**/result.json"), recursive=True))
    excluded_parts = set(EXCLUDED_DATASET_DIRS)
    candidates = {item for item in candidates
                  if not (excluded_parts & set(Path(item).parts))}

    def dataset_name(item):
        parts = Path(item).parts
        return parts[parts.index("outputs") + 1] if "outputs" in parts and len(parts) > parts.index("outputs") + 1 else ""

    if formal_only:
        candidates = {item for item in candidates
                      if dataset_name(item).startswith(FORMAL_DATASET_PREFIXES)}
    ordered = sorted(candidates, key=lambda item: (-_has_ground_truth(item), item))

    cards, records, records_unattributed, seen_cases = [], [], [], set()
    verdict_counts = Counter()
    examined = 0

    for path in ordered:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or "trace" not in data:
            continue
        examined += 1
        case = _resolve_case(path, data)
        value = evaluate_result(data, case)
        verdict = value.get("verdict") or "unknown"
        # 运行器自己判定「没有按设计执行完」的案例不是有效测试：
        # 例如 cut_in 的切入车根本没进入自车车道，此时的碰撞与切入机制无关。
        # 把这类运行计入 valuable 会把"场景没跑成"当成"被测算法有缺陷"。
        if data.get("valid") is False:
            verdict_counts["invalid_run_not_executed"] += 1
            continue
        verdict_counts[verdict] += 1
        if verdict != "valuable":
            continue

        identity = data.get("content_hash") or case.get("content_hash") or str(path)
        if identity in seen_cases:
            continue
        seen_cases.add(identity)

        parts = Path(path).parts
        cell = parts[-4] if len(parts) >= 4 else Path(path).parent.name
        name = parts[parts.index("outputs") + 1] if "outputs" in parts and len(parts) > parts.index("outputs") + 1 else "outputs"
        motion = value.get("motion") or {}
        defect_info = classify_defect(
            value.get("required_decel_mps2"),
            {"decel_mps2": value.get("decel_limit_mps2", LIMIT)},
            self_induced_unavoidable=bool(value.get("self_induced_unavoidable")),
        )
        klass, reason = defect_info["class"], defect_info["why"]
        events = data.get("collision_events") or []
        recipe = case.get("recipe") or {}
        family = recipe.get("family") or value.get("family")
        blueprint = case.get("npc_blueprint") or ""
        opponent = blueprint.split(".")[1] if "." in blueprint else (blueprint or "tesla")

        card = {
            "schema": "defect-card-v2",
            "criterion_version": CRITERION_VERSION,
            "dataset": name,
            "cell": cell,
            "case_hash": identity if len(str(identity)) == 64 else data.get("content_hash"),
            "family": family,
            "parameters": recipe.get("parameters"),
            "verdict": verdict,
            "self_induced_unavoidable": bool(value.get("self_induced_unavoidable")),
            "failure_events": value.get("failure_reasons"),
            "collision_at_s": data.get("collision_time_s"),
            "collision_count": len(events),
            "collision_with": [event.get("other_type") for event in events],
            "judgement_instant": {
                "ego_speed_mps": value.get("ego_speed_mps"),
                "opponent_speed_mps": value.get("opponent_speed_mps"),
                "closing_speed_mps": value.get("closing_speed_mps"),
                "closing_source": value.get("closing_source"),
                "gap_m": value.get("gap_m"),
            },
            "kinematics": {
                "required_decel_mps2": value.get("required_decel_mps2"),
                "physics_limit_mps2": value.get("decel_limit_mps2"),
                "headroom_mps2": value.get("headroom"),
                "solved_by": (value.get("avoidance") or {}).get("solved_by"),
            },
            "physical_consistency": {
                "consistent": motion.get("consistent"),
                "source": motion.get("source"),
                "max_lateral_accel_mps2": motion.get("max_lateral_accel_mps2"),
                "max_lateral_accel_raw_mps2": motion.get("max_lateral_accel_raw_mps2"),
                "window_frames": motion.get("frames"),
            },
            "defect_class": klass,
            "defect_reason": reason,
            "advice": advise(klass, value),
        }
        cards.append(card)
        rel_path = str(Path(path).relative_to(ROOT)) if Path(path).is_relative_to(ROOT) else str(path)
        attributed = family in ALL_FAMILIES
        record = {
            "path": rel_path,
            "family": family,
            "opponent": opponent,
            "defect_class": klass,
            "required": value.get("required_decel_mps2"),
            "gap": value.get("gap_m"),
            "ego_v": value.get("ego_speed_mps"),
            "closing_v": value.get("closing_speed_mps"),
            "a_lat": motion.get("max_lateral_accel_mps2"),
            "source": motion.get("source"),
        }
        (records if attributed else records_unattributed).append(record)

    by_class = Counter(card["defect_class"] for card in cards)
    defect_report = {
        "schema": "defect-report-v2",
        "criterion_version": CRITERION_VERSION,
        "examined": examined,
        "valuable": len(cards),
        "by_class": dict(by_class),
        "cards": cards,
    }
    defect_target.parent.mkdir(parents=True, exist_ok=True)
    defect_target.write_text(json.dumps(defect_report, ensure_ascii=False, indent=2), encoding="utf-8")

    # --- L1: Mechanism Ontology Coverage (with explicit denominator) ---------
    ontology_slots = [(fam, d_cls) for fam in sorted(ALL_FAMILIES) for d_cls in DEFECT_CLASSES]
    covered_slots = sorted({(rec["family"], rec["defect_class"])
                            for rec in records if rec.get("family") in ALL_FAMILIES})
    family_covered = sorted({rec["family"] for rec in records if rec.get("family") in ALL_FAMILIES})

    # --- L2 & L3: Signature Diversity, Entropy, Chao1 & Sensitivity ----------
    signatures = Counter(signature(rec, GAP_BINS, 0.25) for rec in records)
    alt_signatures = Counter(signature(rec, ALT_GAP_BINS, 0.20) for rec in records)
    counts = list(signatures.values())

    coverage_report = {
        "schema": "coverage-report-v2",
        "criterion_version": CRITERION_VERSION,
        "examined_runs": examined,
        "verdict_distribution": dict(verdict_counts),
        "valuable": len(records),
        "valuable_including_unattributed": len(cards),
        "unattributed": {
            "count": len(records_unattributed),
            "note": ("演示副本或缺少 recipe.family/content_hash 的记录："
                     "不计入签名、熵与 Chao1，避免虚增多样性"),
            "records": records_unattributed,
        },
        "distinct_signatures": len(signatures),
        "ontology_coverage": {
            "total_families": len(ALL_FAMILIES),
            "covered_families": len(family_covered),
            "family_coverage_ratio": round(len(family_covered) / max(1, len(ALL_FAMILIES)), 4),
            "covered_family_names": family_covered,
            "total_mechanism_slots": len(ontology_slots),
            "covered_mechanism_slots": len(covered_slots),
            "slot_coverage_ratio": round(len(covered_slots) / max(1, len(ontology_slots)), 4),
            "covered_slots": [list(slot) for slot in covered_slots],
        },
        "diversity_metrics": {
            "shannon_entropy_nats": _shannon_entropy(counts),
            "chao1_estimated_richness": _chao1_richness(counts),
            "binning_sensitivity": {
                "default_bins_signatures": len(signatures),
                "alt_bins_signatures": len(alt_signatures),
            },
        },
        "signatures": [{"signature": list(sig), "count": count}
                       for sig, count in signatures.most_common()],
        "records": records,
    }
    coverage_target.parent.mkdir(parents=True, exist_ok=True)
    coverage_target.write_text(json.dumps(coverage_report, ensure_ascii=False, indent=2), encoding="utf-8")

    if verbose:
        print(f"检查 {examined} 次运行 | valuable 可归属场景: {len(records)}"
              f"（另有 {len(records_unattributed)} 条未归属，不计入多样性）| "
              f"类别分布: {dict(by_class)}")
        print(f"本体覆盖率: 场景族 {len(family_covered)}/{len(ALL_FAMILIES)} "
              f"({coverage_report['ontology_coverage']['family_coverage_ratio']*100:.1f}%), "
              f"机制槽位 {len(covered_slots)}/{len(ontology_slots)} "
              f"({coverage_report['ontology_coverage']['slot_coverage_ratio']*100:.1f}%)")
        print(f"缺陷签名: {len(signatures)} 个 (备选分箱下 {len(alt_signatures)} 个) | "
              f"Shannon 熵: {coverage_report['diversity_metrics']['shannon_entropy_nats']} | "
              f"Chao1 外推丰富度: {coverage_report['diversity_metrics']['chao1_estimated_richness']}")
        print(f"REPORT_DEFECTS : {defect_target}")
        print(f"REPORT_COVERAGE: {coverage_target}")
    return defect_report, coverage_report


def run_report(args):
    """CLI handler for `campaign.py report`."""
    generate_reports(
        scan_root=getattr(args, "scan_root", None),
        defect_out=getattr(args, "defect_out", None),
        coverage_out=getattr(args, "coverage_out", None),
        verbose=True,
    )
