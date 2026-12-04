"""Persistent observations and typed single-/multi-vehicle mechanism cards.

The campaign memory is transient search state.  This module stores durable
observations and abstract mechanism cards so a later task can reuse a prior
interaction without copying its map coordinates or ego-policy conclusion.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ROOT
from .experience import classify_outcome
from .suite_domain import canonical_hash


KB_SCHEMA = "carla-scenario-knowledge-base-v1"
OBS_SCHEMA = "carla-scenario-observation-v1"
MECHANISM_SCHEMA = "carla-interaction-mechanism-v1"
STATUSES = ("candidate", "repeated", "corroborated", "reusable", "retired")
BRANCH_HASH_SCOPE = "canonical_tree_excluding_wall_time_s"


def branch_tree_hash(tree):
    # The original cards were fingerprinted before the wall clock was recorded.
    return canonical_hash({k: v for k, v in tree.items() if k != "wall_time_s"})


def archive_branch_tree(kb, tree, expected_hash):
    if tree.get("status") != "complete" or branch_tree_hash(tree) != expected_hash:
        raise ValueError("分支证据未完成或指纹与经验卡不匹配")
    path = kb / "branch_trees" / (expected_hash + ".json")
    if not path.exists():
        _write_json(path, tree)
    elif branch_tree_hash(_read_json(path, {})) != expected_hash:
        raise ValueError("已有分支树副本指纹错误")
    return path


def persist_branch_experience(kb, out, base, tree, reference, proposals):
    fingerprint = branch_tree_hash(tree)
    archive_branch_tree(kb, tree, fingerprint)
    card = {"schema": "carla-branch-experience-v1", "source_tree": str(out.resolve() / "tree.json"),
            "source_tree_hash": fingerprint, "hash_scope": BRANCH_HASH_SCOPE,
            "family": base["recipe"]["family"], "policy": base["policy"], "map": base["map"],
            "decision_state": reference, "selection": tree["selection"], "proposals": proposals,
            "outcomes": tree["nodes"][1:], "status": "observed_candidate", "failure_claim": None}
    path = kb / "branch_experiences" / (canonical_hash(card)[:20] + ".json")
    _write_json(path, card)
    return path


def search_branch_experiences(kb, case, limit=3):
    """Retrieve observed alternatives at this stop gate without following machine-specific source paths."""
    matches = []
    event_ids = sorted(e["id"] for e in case["events"])
    actors = {a["id"] for a in case["actors"]} | {"ego"}
    for path in sorted((kb / "branch_experiences").glob("*.json")):
        card = _read_json(path, {})
        if (card.get("schema") != "carla-branch-experience-v1" or card.get("status") != "observed_candidate"
                or card.get("failure_claim") is not None or canonical_hash(card)[:20] != path.stem
                or card.get("map") != case["map"] or card.get("policy") != case["policy"]
                or card.get("family", "brake_then_merge") != case["recipe"]["family"]):
            continue
        gate = card.get("decision_state", {})
        if sorted(gate.get("events_completed", [])) != event_ids or set(gate.get("vehicles", {})) != actors:
            continue
        tree_hash = card.get("source_tree_hash", "")
        if not isinstance(tree_hash, str) or len(tree_hash) != 64 or any(c not in "0123456789abcdef" for c in tree_hash):
            continue
        tree = _read_json(kb / "branch_trees" / (tree_hash + ".json"), {})
        if tree.get("status") != "complete" or branch_tree_hash(tree) != tree_hash:
            continue
        candidates = {p["id"]: p for p in card["proposals"]}
        outcomes = []
        for node in tree["nodes"][1:]:
            execution = node["branching"]
            if not node["valid"] or not (execution.get("prefix_comparison") or {}).get("within_tolerance"):
                continue
            proposal = candidates[node["proposal_id"]]
            outcomes.append({"proposal_id": proposal["id"], "commands": proposal["commands"],
                "any_collision": node["any_collision"], "ego_progress_after_fork_m": execution["ego_progress_after_fork_m"]})
            if recovery := execution.get('queue_recovery'):
                outcomes[-1]['queue_recovery'] = {k: recovery[k] for k in ('schema', 'status', 'latency_from_onset_s',
                    'latency_from_confirmation_s', 'review_candidate', 'failure_claim')}
            if cycles := execution.get('queue_cycles'):
                outcomes[-1]['queue_cycles'] = {k: cycles[k] for k in ('schema', 'status', 'review_candidate', 'failure_claim')}
                outcomes[-1]['queue_cycles']['cycles'] = [{k: c[k] for k in ('anchor_s','end_s','end_reason')} |
                    {'status': c['assessment']['status'], 'latency_from_onset_s': c['assessment']['latency_from_onset_s']}
                    for c in cycles['cycles']]
        if outcomes:
            matches.append({"card_id": path.stem, "tree_hash": tree_hash, "outcomes": outcomes,
                "deferred_unexecuted": [s["id"] for s in tree["selection"] if s["status"] == "deferred"],
                "status": "observed_candidate", "failure_claim": None})
        if len(matches) >= limit:
            break
    return matches

MECHANISMS = {
    "lead_brake": {
        "name": "前车制动纵向冲突",
        "description": "同车道前车在自车接近后制动，形成纵向跟驰压力。",
        "actor_pattern": ["ego:lane_following", "npc:lead_vehicle"],
        "transfer_conditions": ["same_direction_lane", "sufficient_longitudinal_road"],
        "non_transferable": ["map_coordinates", "ego_policy_failure_claim"],
    },
    "stopped_vehicle": {
        "name": "同车道静止障碍",
        "description": "同车道静止车辆迫使自车制动或避让。",
        "actor_pattern": ["ego:lane_following", "npc:stationary_obstacle"],
        "transfer_conditions": ["drivable_lane", "sufficient_visibility_or_reaction_distance"],
        "non_transferable": ["map_coordinates", "ego_policy_failure_claim"],
    },
    "cut_in": {
        "name": "相邻车道短间距加塞",
        "description": "同向相邻车道车辆在自车接近时切入自车车道，形成横向冲突。",
        "actor_pattern": ["ego:lane_following", "npc:adjacent_lane_cut_in"],
        "transfer_conditions": ["same_direction_adjacent_lane", "mergeable_lane_segment"],
        "non_transferable": ["map_coordinates", "ego_policy_failure_claim"],
    },
    "brake_then_merge": {
        "name": "前车制动与状态依赖侧车切入",
        "description": "前车接近后制动；侧车等待前车动作启动及自车制动、间距条件，再切入自车路线。",
        "actor_pattern": ["ego:fixed_policy", "lead:braking", "merging:state_dependent_merge"],
        "transfer_conditions": ["straight_route", "same_direction_adjacent_lane", "sufficient_initial_spacing"],
        "non_transferable": ["map_coordinates", "ego_brake_cause", "ego_policy_failure_claim"],
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def default_kb_path() -> Path:
    return ROOT / "knowledge_base"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)


def _observation_id(scenario: dict[str, Any], result: dict[str, Any], case_id: str) -> str:
    payload = {
        "case_id": case_id,
        "content_hash": scenario.get("content_hash"),
        "policy": scenario.get("policy"),
        "result": {k: result.get(k) for k in (
            "valid", "failure_labels", "collision", "min_ttc_s",
            "min_clearance_proxy_m", "progress_m", "collision_time_s")},
    }
    if result.get("runtime_semantics", "").startswith("multi-vehicle-events-v2.2"):
        payload["monitoring"] = {key: result.get(key) for key in ("runtime_semantics", "runtime_source_sha256",
            "background_pair_collision", "any_collision", "background_collision_events", "event_diagnostics")}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False, allow_nan=False).encode()).hexdigest()[:20]
    return f"obs_{digest}"


def _mechanism_id(family: str) -> str:
    return "multi_npc_brake_then_merge_v1" if family == "brake_then_merge" else f"single_npc_{family}_v1"


def _status(observations: list[dict[str, Any]]) -> str:
    # This is deliberately conservative.  Cross-context corroboration is
    # evidence for review; reusable remains a manual decision.
    if len(observations) >= 2:
        contexts = {(o.get("policy", {}).get("source_sha256"), o.get("map"))
                    for o in observations}
        if len(contexts) >= 2:
            return "corroborated"
        return "repeated"
    return "candidate"


def _make_observation(scenario: dict[str, Any], result: dict[str, Any], case_id: str,
                      source_suite: Path, artifact_dir: Path, source_case: Path) -> dict[str, Any]:
    obs_id = _observation_id(scenario, result, case_id)
    family = scenario["recipe"]["family"]
    target_artifact = artifact_dir / obs_id
    target_artifact.mkdir(parents=True, exist_ok=True)
    for filename in ("scenario.json", "result.json"):
        source = source_case / filename
        if source.is_file():
            shutil.copy2(source, target_artifact / filename)
    policy = scenario.get("policy", {})
    return {
        "schema": OBS_SCHEMA,
        "observation_id": obs_id,
        "recorded_at": utc_now(),
        "case_id": case_id,
        "mechanism_id": _mechanism_id(family),
        "family": family,
        "map": scenario.get("map"),
        "policy": policy,
        "simulation": {"dt": scenario.get("dt"), "horizon": scenario.get("horizon"),
                        "ego_blueprint": scenario.get("ego_blueprint"),
                        "npc_blueprint": scenario.get("npc_blueprint")},
        "parameters": scenario["recipe"].get("parameters", {}),
        "interaction": {"actors": scenario.get("actors", []), "events": scenario.get("events", []),
            "intent": scenario.get("interaction_intent"), "event_status": result.get("event_status", []),
            "event_log": result.get("interaction_events", []), "actor_metrics": result.get("actors", {}),
            "npc_safety": scenario.get("npc_safety"), "event_diagnostics": result.get("event_diagnostics", [])},
        "branching": {"continuation": scenario.get("continuation"), "execution": result.get("branching")},
        "outcome": classify_outcome(result),
        "evidence": {key: result.get(key) for key in (
            "valid", "failure_labels", "collision", "min_ttc_s",
            "min_clearance_proxy_m", "progress_m", "target_event_time_s",
            "collision_time_s", "route_complete", "simulated_time_s", "server_version", "runtime_semantics",
            "collision_scope", "background_pair_collision", "background_collision_events", "any_collision", "invalid_reasons")},
        "evidence_review": {"generation_eligible": not (scenario.get("schema") == "carla-test-case-v2" and
            not result.get("runtime_semantics", "").startswith("multi-vehicle-events-v2.2")),
            "note": "旧多车记录未监测背景车碰撞，须重新验证；保留原始观察。"},
        "source": {"suite": str(source_suite), "case": str(source_case.relative_to(source_suite.parent)),
                   "artifact_dir": str(target_artifact.relative_to(artifact_dir.parent))},
    }


def _make_mechanism(family: str, observations: list[dict[str, Any]]) -> dict[str, Any]:
    historical_count = len(observations)
    observations = [o for o in observations if o.get("evidence_review", {}).get("generation_eligible", True)]
    definition = MECHANISMS[family]
    counts = {name: sum(o["outcome"] == name for o in observations)
              for name in ("failure_observed", "near_miss", "safe_observation", "invalid")}
    return {
        "schema": MECHANISM_SCHEMA,
        "mechanism_id": _mechanism_id(family),
        "family": family,
        **definition,
        # Different generated multi-vehicle cases are not repeat validation.
        "status": "candidate" if family == "brake_then_merge" else _status(observations),
        "evidence": {"observation_ids": [o["observation_id"] for o in observations],
                      "historical_observation_count": historical_count,
                      "observation_count": len(observations), "outcome_counts": counts,
                      "policies": sorted({o.get("policy", {}).get("name") for o in observations if o.get("policy")}),
                      "policy_hashes": sorted({o.get("policy", {}).get("source_sha256") for o in observations
                                                if o.get("policy", {}).get("source_sha256")}),
                      "maps": sorted({o.get("map") for o in observations if o.get("map")}),
                      "last_updated": utc_now()},
        "reuse_rule": "作为新任务的机制先验；必须在当前地图、自车策略和 CARLA 版本下重新编译与验证。",
    }


def ensure_kb(path: Path) -> Path:
    path = path.resolve()
    for name in ("observations", "mechanisms", "artifacts"):
        (path / name).mkdir(parents=True, exist_ok=True)
    index = path / "index.json"
    if not index.exists():
        _write_json(index, {"schema": KB_SCHEMA, "created_at": utc_now(),
                            "updated_at": utc_now(), "observations": [], "mechanisms": []})
    return path


def ingest_suite(suite_path: Path, kb_path: Path | None = None) -> dict[str, Any]:
    kb = ensure_kb(kb_path or default_kb_path())
    suite_path = suite_path.resolve()
    manifest = _read_json(suite_path, None)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("cases"), list):
        raise ValueError("suite.json 格式无效，缺少 cases")
    index = _read_json(kb / "index.json", {})
    known = set(index.get("observations", []))
    added: list[str] = []
    for entry in manifest["cases"]:
        case_id = entry.get("id")
        if not case_id or not entry.get("path"):
            continue
        scenario_path = (suite_path.parent / entry["path"]).resolve()
        if not scenario_path.is_relative_to(suite_path.parent):
            raise ValueError("案例路径超出 suite 目录")
        result_path = scenario_path.parent / "result.json"
        if not scenario_path.is_file() or not result_path.is_file():
            continue
        scenario = _read_json(scenario_path, None)
        result = _read_json(result_path, None)
        if not isinstance(scenario, dict) or not isinstance(result, dict):
            continue
        obs_id = _observation_id(scenario, result, case_id)
        if obs_id in known:
            continue
        if scenario.get("id") != case_id or result.get("case_id", case_id) != case_id:
            raise ValueError("场景/结果 case id 与 manifest 不一致")
        if scenario.get("schema") == "carla-test-case-v2":
            from .suite_domain import validate_case
            validate_case(scenario)
            if entry.get("hash", scenario["content_hash"]) != scenario["content_hash"] or result.get("content_hash") != scenario["content_hash"]:
                raise ValueError("v2 场景/结果指纹与 manifest 不一致")
        observation = _make_observation(scenario, result, case_id, suite_path, kb / "artifacts", scenario_path.parent)
        _write_json(kb / "observations" / f"{obs_id}.json", observation)
        known.add(obs_id)
        added.append(obs_id)
    observations = [_read_json(kb / "observations" / f"{obs_id}.json", {}) for obs_id in sorted(known)]
    observations = [o for o in observations if o]
    families = sorted({o.get("family") for o in observations if o.get("family") in MECHANISMS})
    for family in families:
        group = [o for o in observations if o.get("family") == family]
        mechanism_path = kb / "mechanisms" / f"{_mechanism_id(family)}.json"
        card = _make_mechanism(family, group)
        previous = _read_json(mechanism_path, {})
        if previous.get("manual_status"):
            card.update({"status": previous["status"], "manual_status": True,
                         "status_history": previous.get("status_history", [])})
        _write_json(mechanism_path, card)
    index.update({"schema": KB_SCHEMA, "updated_at": utc_now(), "observations": sorted(known),
                  "mechanisms": [_mechanism_id(family) for family in families],
                  "source_suites": sorted(set(index.get("source_suites", [])) | {str(suite_path)})})
    _write_json(kb / "index.json", index)
    return {"kb": str(kb), "suite": str(suite_path), "added": added,
            "observation_count": len(observations), "mechanism_count": len(families)}


def search_kb(kb_path: Path | None = None, family: str | None = None,
              mechanism: str | None = None, policy: str | None = None,
              map_name: str | None = None, status: str | None = None,
              limit: int = 10) -> dict[str, Any]:
    kb = ensure_kb(kb_path or default_kb_path())
    index = _read_json(kb / "index.json", {})
    mechanisms = []
    for mechanism_id in index.get("mechanisms", []):
        card = _read_json(kb / "mechanisms" / f"{mechanism_id}.json", None)
        if not card:
            continue
        if family and card.get("family") != family:
            continue
        if mechanism and mechanism_id != mechanism and card.get("name") != mechanism:
            continue
        if status and card.get("status") != status:
            continue
        if status is None and card.get("status") == "retired":
            continue
        evidence = card.get("evidence", {})
        if policy and policy not in evidence.get("policies", []) and policy not in evidence.get("policy_hashes", []):
            continue
        if map_name and map_name not in evidence.get("maps", []):
            continue
        mechanisms.append(card)
    mechanisms.sort(key=lambda c: c["mechanism_id"])
    observations = []
    mechanisms = mechanisms[:limit]
    allowed = {item["mechanism_id"] for item in mechanisms}
    for obs_id in index.get("observations", []):
        observation = _read_json(kb / "observations" / f"{obs_id}.json", None)
        if observation and observation.get("mechanism_id") in allowed:
            if not observation.get("evidence_review", {}).get("generation_eligible", True):
                continue
            if map_name and observation.get("map") != map_name:
                continue
            if policy and policy not in (observation.get("policy", {}).get("name"), observation.get("policy", {}).get("source_sha256")):
                continue
            observations.append(observation)
    observations.sort(key=lambda o: o["observation_id"])
    return {"schema": KB_SCHEMA, "kb": str(kb), "mechanisms": mechanisms[:limit],
            "observations": observations[: max(limit * 3, limit)]}


def promote_mechanism(mechanism_id: str, status: str, kb_path: Path | None = None) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"status 必须是 {', '.join(STATUSES)}")
    kb = ensure_kb(kb_path or default_kb_path())
    path = kb / "mechanisms" / f"{mechanism_id}.json"
    card = _read_json(path, None)
    if not card:
        raise FileNotFoundError(f"知识库中不存在机制：{mechanism_id}")
    card.setdefault("status_history", []).append({"from": card["status"], "to": status, "at": utc_now()})
    card["status"] = status
    card["manual_status"] = True
    card.setdefault("evidence", {})["last_updated"] = utc_now()
    _write_json(path, card)
    return card
