"""离线轨迹反事实回放器（0 次 CARLA）：用连续制动物理交叉验证单帧闭式判据。

单帧闭式判据 `a_req = c²/(2·usable_gap)` 在 onset 瞬间把"邻道并排的小净空"当成
"同车道瞬时阻挡"，会给出 49–68 m/s² 这类远超极限、但实际并不发生碰撞的数值。
本模块改用另一种口径：保留记录到的实际净距序列，只把**主车的位置**替换为
"从 onset 起按给定减速度制动"的反事实位置，再问最小净距是否仍为正。

这与闭式判据是两条独立路径：
- 闭式：假设对手静止、只用一个瞬间的接近速度；
- 回放：使用对手的**真实后续轨迹**，逐帧积分。

两者一致 ⇒ 结论稳健；不一致 ⇒ 说明该场景的判定依赖瞬时投影假设，需在论文中说明。
"""
import json
import math
from pathlib import Path

from .value import PHYSICAL_LIMITS, _select_multi_onset_and_actor

SCHEMA = "rollout-solvability-v1"

# 术语约定（论文与代码保持一致）：本模块是 **1D longitudinal counterfactual braking
# rollout**，只沿路线纵向重放主车制动轨迹并复用记录到的净距序列；
# 它不是完整的 2D 包围盒回放，任何表述都不得夸大。


def _ego_travel(v0, t, lag_s, decel_mps2):
    """Distance the ego travels when it brakes after `lag_s` at `decel_mps2`."""
    if t <= lag_s:
        return v0 * t
    tb = min(t - lag_s, v0 / decel_mps2 if decel_mps2 > 0 else t)
    return v0 * lag_s + v0 * tb - 0.5 * decel_mps2 * tb * tb


def _hazard_gap(row, hazard):
    """Per-frame clearance to the hazard actor, falling back to the global minimum.

    `clearance_proxy_m` on a row is `min()` over all background actors. In multi-actor
    families (brake_then_merge, queue_occupy) that can belong to an actor that never
    makes contact, which would contaminate the counterfactual clearance series.
    """
    if hazard:
        actor = (row.get("actors") or {}).get(hazard) or {}
        gap = actor.get("clearance_proxy_m")
        if isinstance(gap, (int, float)):
            return gap
    return row.get("clearance_proxy_m")


def rollout_min_clearance(trace, onset_index, ego_speed, lag_s, decel_mps2, hazard=None):
    """Minimum counterfactual clearance (m) over the recorded horizon.

    A 1D longitudinal counterfactual: keep the recorded clearance series and add the
    distance the ego would have saved by braking from the onset instant instead of
    driving its actual profile. It is not a full 2D bounding-box replay.
    """
    t0 = float(trace[onset_index].get("time_s") or 0.0)
    best = None
    for row in trace[onset_index:]:
        gap = _hazard_gap(row, hazard)
        if not isinstance(gap, (int, float)):
            continue
        t = float(row.get("time_s") or 0.0) - t0
        if t < 0:
            continue
        actual = float(row.get("progress_m") or 0.0)
        counterfactual = _ego_travel(float(ego_speed), t, lag_s, decel_mps2)
        saved = actual - (float(trace[onset_index].get("progress_m") or 0.0) + counterfactual)
        clearance = float(gap) + saved
        best = clearance if best is None else min(best, clearance)
    return best


def evaluate_rollout(result, case=None, limits=None):
    """Return the rollout-based solvability verdict for one finished run."""
    limit = limits or PHYSICAL_LIMITS
    lag_s = float(limit.get("actuation_lag_s", 0.0))
    decel = float(limit.get("decel_mps2", 8.0))
    trace = result.get("trace") or []
    onset_index, hazard = _select_multi_onset_and_actor(trace, result, case)
    if onset_index is None or len(trace) <= onset_index + 1:
        return {"schema": SCHEMA, "available": False, "why": "无可用危险起始帧"}
    ego_speed = float(trace[onset_index].get("ego_speed_mps") or 0.0)
    min_clr = rollout_min_clearance(trace, onset_index, ego_speed, lag_s, decel, hazard=hazard)
    if min_clr is None:
        return {"schema": SCHEMA, "available": False, "why": "trace 缺 clearance_proxy_m"}
    return {
        "schema": SCHEMA,
        "available": True,
        "hazard_actor": hazard,
        "ego_speed_mps": round(ego_speed, 3),
        "decel_mps2": decel,
        "actuation_lag_s": lag_s,
        "min_counterfactual_clearance_m": round(min_clr, 3),
        "rollout_solvable": bool(min_clr > 0.0),
         "frames_used": len(trace) - onset_index,
    }


def compare(scan_root="outputs", formal_only=True, out_path=None):
    """Cross-check the closed-form criterion against the rollout on every scanned run."""
    from .report import FORMAL_DATASET_PREFIXES, EXCLUDED_DATASET_DIRS, _resolve_case
    from .value import evaluate_result
    import glob

    base = Path(scan_root)
    candidates = set(glob.glob(str(base / "**/cases/online_case/result.json"), recursive=True))
    candidates |= set(glob.glob(str(base / "**/result.json"), recursive=True))
    excluded = set(EXCLUDED_DATASET_DIRS)

    def dataset_name(item):
        parts = Path(item).parts
        return parts[parts.index("outputs") + 1] if "outputs" in parts else ""

    rows, seen = [], set()
    for path in sorted(candidates):
        if excluded & set(Path(path).parts):
            continue
        if formal_only and not dataset_name(path).startswith(FORMAL_DATASET_PREFIXES):
            continue
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or "trace" not in data or data.get("valid") is False:
            continue
        case = _resolve_case(path, data)
        ident = data.get("content_hash") or case.get("content_hash") or path
        if ident in seen:
            continue
        seen.add(ident)
        closed = evaluate_result(data, case)
        roll = evaluate_rollout(data, case)
        if not roll.get("available"):
            continue
        rows.append({
            "path": path,
            "verdict": closed.get("verdict"),
            "closed_form_solvable": bool(closed.get("reference_solvable")),
            "required_decel_mps2": closed.get("required_decel_mps2"),
            "rollout_solvable": roll["rollout_solvable"],
            "min_counterfactual_clearance_m": roll["min_counterfactual_clearance_m"],
            "ego_speed_mps": roll["ego_speed_mps"],
        })

    agree = sum(1 for r in rows if r["closed_form_solvable"] == r["rollout_solvable"])
    valuable = [r for r in rows if r["verdict"] == "valuable"]
    valuable_agree = sum(1 for r in valuable if r["rollout_solvable"])
    summary = {
        "schema": "rollout-comparison-v1",
        "runs": len(rows),
        "agreement": agree,
        "agreement_ratio": round(agree / max(1, len(rows)), 4),
        "closed_form_solvable": sum(1 for r in rows if r["closed_form_solvable"]),
        "rollout_solvable": sum(1 for r in rows if r["rollout_solvable"]),
        "valuable_runs": len(valuable),
        "valuable_also_solvable_by_rollout": valuable_agree,
        "rows": rows,
    }
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def run_rollout_check(args):
    summary = compare(scan_root=getattr(args, "scan_root", None) or "outputs",
                      formal_only=not getattr(args, "all_datasets", False),
                      out_path=getattr(args, "out", None))
    print(f"回放交叉验证：{summary['runs']} 个有效运行，"
          f"与闭式判据一致 {summary['agreement']} "
          f"({summary['agreement_ratio']*100:.1f}%)")
    print(f"  闭式可解 {summary['closed_form_solvable']} / 回放可解 {summary['rollout_solvable']}")
    print(f"  valuable {summary['valuable_runs']} 个中，回放同样判可解 "
          f"{summary['valuable_also_solvable_by_rollout']} 个")
    return summary
