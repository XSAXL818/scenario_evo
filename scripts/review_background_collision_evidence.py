"""Quarantine legacy multi-car evidence from generation; preserve original results.

Run from the project root after the collision-monitoring correction. Idempotent.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario_evo.config import ROOT
from scenario_evo.pipeline import write_json
from scenario_evo.knowledge_base import ingest_suite


def main():
    kb = ROOT / "knowledge_base"
    reviewed = []
    for path in (kb / "observations").glob("*.json"):
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("family") != "brake_then_merge":
            continue
        semantics = value.get("evidence", {}).get("runtime_semantics") or ""
        if semantics.startswith("multi-vehicle-events-v2.2"):
            continue
        value["evidence_review"] = {"generation_eligible": False,
            "note": "旧多车观察未监测背景车碰撞；valid/碰撞字段仅为历史结果，须重新验证。",
            "reference": "outputs/multi_vehicle_original_npc_collision_audit.json",
            "scope": "missing_monitoring_not_claim_all_cases_collided"}
        write_json(path, value)
        reviewed.append(value["observation_id"])
    # Refresh mechanism aggregates without modifying original artifacts/results.
    ingest_suite(ROOT / "outputs/multi_vehicle_llm_v2/suite.json", kb)
    write_json(ROOT / "outputs/background_collision_evidence_review.json", {
        "reviewed_ids": sorted(reviewed), "original_results_preserved": True,
        "reason": "Legacy multi-vehicle observations lack NPC collision monitoring"})
    print(f"Reviewed {len(reviewed)} legacy observations; raw artifacts preserved")


if __name__ == "__main__":
    main()
