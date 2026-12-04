"""Deterministic experience cards and retrieval for campaign evolution.

The store deliberately uses normalized parameter distance instead of an
embedding model.  This keeps retrieval auditable and reproducible while the
scenario space is still small and typed.
"""
from __future__ import annotations

from typing import Any, Iterable

from .suite_domain import ALL_FAMILIES


NEAR_MISS_TTC_S = 1.5
NEAR_MISS_CLEARANCE_M = 3.0


def classify_outcome(result: dict[str, Any]) -> str:
    """Classify observable evidence without claiming an internal root cause."""
    if not result.get("valid", False):
        return "invalid"
    if result.get("failure_labels"):
        # A single rollout is an observed candidate; repeat validation is
        # required before calling it stable or confirmed.
        return "failure_observed"
    ttc = result.get("min_ttc_s")
    clearance = result.get("min_clearance_proxy_m")
    if ((isinstance(ttc, (int, float)) and ttc <= NEAR_MISS_TTC_S)
            or (isinstance(clearance, (int, float)) and clearance <= NEAR_MISS_CLEARANCE_M)):
        return "near_miss"
    return "safe_observation"


def make_card(case_id: str, recipe: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Create a compact, prompt-safe card from one executed case."""
    family = recipe["family"]
    return {
        "case_id": case_id,
        "family": family,
        "parameters": dict(recipe["parameters"]),
        "outcome": classify_outcome(result),
        "failure_labels": list(result.get("failure_labels", [])),
        "collision": bool(result.get("collision", False)),
        "valid": bool(result.get("valid", False)),
        "min_ttc_s": result.get("min_ttc_s"),
        "min_clearance_proxy_m": result.get("min_clearance_proxy_m"),
        "progress_m": result.get("progress_m"),
        "target_event_time_s": result.get("target_event_time_s"),
        "collision_time_s": result.get("collision_time_s"),
        "interaction_events": result.get("interaction_events", []),
        "event_status": result.get("event_status", []),
        "event_diagnostics": result.get("event_diagnostics", []),
        "invalid_reasons": result.get("invalid_reasons", []),
        "background_pair_collision": result.get("background_pair_collision"),
        "collision_scope": result.get("collision_scope", "ego_only_background_unmonitored"),
        "evidence_note": {
            "failure_observed": "有效运行且观察到失败标签；仍需重复执行验证稳定性。",
            "near_miss": "有效运行但仅达到近失阈值；用于风险邻域细化，不等同于失败。",
            "safe_observation": "有效运行且未达到当前近失阈值；仅代表本次观察，不证明安全。",
            "invalid": "运行或目标事件无效；优先修复可执行性，不用于支持失效结论。",
        }[classify_outcome(result)],
    }


def _distance(a: dict[str, Any], b: dict[str, Any]) -> float:
    bounds = ALL_FAMILIES[a["family"]]
    values = []
    for key, (low, high) in bounds.items():
        span = max(float(high) - float(low), 1.0)
        values.append(abs(float(a["parameters"][key]) - float(b["parameters"][key])) / span)
    return sum(values) / len(values) if values else 1.0


def retrieve(cards: Iterable[dict[str, Any]], query_recipes: Iterable[dict[str, Any]],
             limit_per_family: int = 2) -> list[dict[str, Any]]:
    """Return deterministic nearest evidence cards for the next batch."""
    queries = list(query_recipes)
    ranked: list[tuple[float, dict[str, Any]]] = []
    outcome_bonus = {"failure_observed": 0.35, "near_miss": 0.2,
                     "safe_observation": 0.05, "invalid": -0.1}
    for card in cards:
        matching = [q for q in queries if q["family"] == card["family"]]
        if not matching:
            continue
        distance = min(_distance(card, q) for q in matching)
        score = 1.0 - distance + outcome_bonus.get(card["outcome"], 0.0)
        ranked.append((score, card))
    selected: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for _, card in sorted(ranked, key=lambda item: (-item[0], item[1]["case_id"])):
        family = card["family"]
        if counts.get(family, 0) >= limit_per_family:
            continue
        selected.append(card)
        counts[family] = counts.get(family, 0) + 1
    return selected


def build_index(cards: Iterable[dict[str, Any]]) -> dict[str, Any]:
    cards = list(cards)
    return {
        "schema": "carla-experience-index-v1",
        "near_miss_thresholds": {"min_ttc_s": NEAR_MISS_TTC_S,
                                  "min_clearance_proxy_m": NEAR_MISS_CLEARANCE_M},
        "cards": cards,
        "counts": {outcome: sum(c["outcome"] == outcome for c in cards)
                   for outcome in ("failure_observed", "near_miss", "safe_observation", "invalid")},
    }
