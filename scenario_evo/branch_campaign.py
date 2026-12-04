"""Bounded one-node branching experiment; three proposals and two executions."""
import copy
import json
import time
from pathlib import Path
from .config import ROOT
from .pipeline import write_json
from .suite_domain import validate_case, canonical_hash
from .interaction import interaction_hash
from .branching import CAPABILITIES, select_proposals
from .suite_export import export_case
from .suite_runtime import SuiteRuntime
from .knowledge_base import (search_kb, ingest_suite, persist_branch_experience, search_branch_experiences)


def load_patterns(folder, tags):
    result = []
    for path in sorted(folder.glob("*.json")):
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("schema") != "carla-interaction-pattern-draft-v1":
            continue
        if set(value.get("retrieval_tags", [])) & set(tags):
            result.append(value)
    return result[:3]


def compact_observations(knowledge):
    return [{"observation_id": o["observation_id"], "map": o["map"], "policy": o["policy"]["source_sha256"],
             "outcome": o["outcome"], **{k: o["evidence"].get(k) for k in (
                "valid", "any_collision", "invalid_reasons", "min_ttc_s", "simulated_time_s")},
             "events": [{"id": e["id"], "status": e["status"]} for e in o["interaction"]["event_status"]]}
            for o in knowledge["observations"]]


def compact_trace(rows):
    # Include both endpoints of the last ~2 s. The full tick trace stays on disk.
    indices = sorted({round(i * (len(rows)-1) / 5) for i in range(6)}) if rows else []
    return [{"time_s": row["time_s"], "ego_speed_mps": row["ego_speed_mps"], "ego_brake": row["ego_brake"],
             "actors": {aid: {k: state[k] for k in ("speed_mps", "longitudinal_m", "lateral_m")}
                        for aid, state in row["actors"].items()}} for row in (rows[i] for i in indices)]


def run_branches(args):
    base = validate_case(json.loads(args.case.read_text(encoding="utf-8")))
    if base["schema"] != "carla-test-case-v2" or "continuation" in base:
        raise ValueError("首版分支要求无 continuation 的 v2 场景")
    if base.get("npc_safety", {}).get("mode") != "avoid_background_collisions":
        raise ValueError("分支公共前缀必须显式开启背景车避碰")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    runtime = SuiteRuntime()
    client = None
    if args.mode == "llm":
        from .llm import ChatClient
        client = ChatClient()
    kb_path = args.knowledge_base or ROOT / "knowledge_base"
    patterns = load_patterns(kb_path / "interaction_patterns", ["queue", "stop_and_go", "traffic_recovery"])
    knowledge = search_kb(kb_path, family=base["recipe"]["family"], limit=3)
    previous_branches = search_branch_experiences(kb_path, base)
    write_json(out / "knowledge_snapshot.json", {"patterns": patterns, "observations": knowledge, "previous_branches": previous_branches})
    prompt = (ROOT / "prompts/online_proposer.txt").read_text(encoding="utf-8")
    (out / "online_prompt.txt").write_text(prompt, encoding="utf-8")
    actor_ids = {a["id"] for a in base["actors"]}
    duration = args.duration
    tree = {"schema": "carla-branch-search-v1", "status": "running", "mode": args.mode,
        "root_case_hash": base["content_hash"], "proposal_count": 3, "execution_limit": 2,
        "max_depth": 1, "llm_request_limit": 1 if client else 0,
        "budget": {"max_prefix_runs": 3, "max_simulated_time_s": base["horizon"] * 3 + duration * 2,
                   "max_tick_steps_excluding_settle_and_sensor_drain": round((base["horizon"] * 3 + duration * 2) / base["dt"])},
        "prompt_hash": canonical_hash(prompt), "nodes": [], "selection": []}
    objective = getattr(args, "objective", None)
    if objective:
        tree["objective"] = objective
    manifest = {"schema": "carla-test-suite-v1", "status": "running", "mode": "online_branch_" + args.mode,
                "policy": runtime.policy, "cases": []}
    saved = {}
    started = time.perf_counter()

    def save():
        write_json(out / "tree.json", tree)
        write_json(out / "suite.json", manifest)
        write_json(out / "llm_usage.json", client.records if client else [])

    def decision_hook(context):
        payload = {"snapshot": context["snapshot"], "recent_trace": compact_trace(context["recent_trace"]), "capabilities": CAPABILITIES, "duration_s": duration,
            "proposal_count": 3, "actors": base["actors"], "policy": base["policy"],
            "retrieved_patterns": patterns, "retrieved_observations": compact_observations(knowledge),
            "previous_branches": previous_branches,
            "rule": "只控制背景车；同一观察节点提出不同后续；不强制交通恢复；最多执行两条"}
        if objective:
            payload["exploration_objective"] = objective
        saved["context"] = copy.deepcopy(context)
        write_json(out / "decision_input.json", payload)
        try:
            response = client.ask("online_proposer", payload) if client else json.loads(args.proposals.read_text(encoding="utf-8"))
        finally:
            save()
        write_json(out / "decision_output.json", response)
        proposals = response.get("proposals")
        if not isinstance(proposals, list) or len(proposals) != 3:
            raise ValueError("在线提案须恰好三个；不回退脚本候选")
        selected, audit = select_proposals(proposals, actor_ids, duration)
        tree["selection"] = audit
        saved["selected"] = selected
        if len(selected) < 2:
            raise ValueError("没有两个通过校验且执行行为不同的候选；不自动重试付费请求")
        save()
        return args.mode

    save()
    try:
        root = runtime.run(base, decision_hook=decision_hook)
        write_json(out / "prefix_result.json", root)
        if not saved.get("context") or not root["valid"] or root.get("any_collision"):
            raise ValueError("公共前缀未到达无碰撞且事件完成的停车决策节点")
        reference = saved["context"]["snapshot"]
        write_json(out / "fork_state.json", reference)
        tree["nodes"].append({"id": "root", "decision_state": reference})
        for index, proposal in enumerate(saved["selected"], 1):
            case = copy.deepcopy(base)
            case["id"] = f"branch_{index:02d}"
            case["continuation"] = {"schema": "carla-branch-continuation-v1", "reference_state": reference,
                "proposal": proposal, "duration_s": duration,
                "tolerances": {"position_m": 1.5, "speed_mps": 0.5, "yaw_deg": 10.0, "time_s": 1.0}}
            case["content_hash"] = interaction_hash(case)
            validate_case(case)
            folder = out / "cases" / case["id"]
            exports = export_case(case, folder)
            record = out / "videos" / case["id"] if args.record else None
            result = runtime.run(case, recording_dir=record)
            write_json(folder / "result.json", result)
            manifest["cases"].append({"id": case["id"], "family": case["recipe"]["family"],
                "path": f"cases/{case['id']}/scenario.json", "hash": case["content_hash"],
                "valid": result["valid"], "failure_labels": result["failure_labels"], "exports": exports})
            tree["nodes"].append({"id": case["id"], "parent": "root", "proposal_id": proposal["id"],
                "intent": proposal["intent"], "valid": result["valid"], "any_collision": result.get("any_collision"),
                "branching": result["branching"], "result": f"cases/{case['id']}/result.json"})
            save()
            print(f"{case['id']} valid={result['valid']} any_collision={result.get('any_collision')} continuation_progress={result['branching']['ego_progress_after_fork_m']}", flush=True)
        tree["status"] = "complete"
        manifest["status"] = "complete"
        tree["actual_simulated_time_s"] = root["simulated_time_s"] + sum(
            json.loads((out / entry["path"]).with_name("result.json").read_text(encoding="utf-8"))["simulated_time_s"]
            for entry in manifest["cases"])
        tree["wall_time_s"] = time.perf_counter() - started
        save()
        ingest_suite(out / "suite.json", kb_path)
        persist_branch_experience(kb_path, out, base, tree, reference,
            json.loads((out / "decision_output.json").read_text(encoding="utf-8"))["proposals"])
    except Exception as exc:
        tree.update(status="failed", error_type=type(exc).__name__, error=str(exc))
        manifest["status"] = "failed"
        tree["wall_time_s"] = time.perf_counter() - started
        save()
        raise
    print(f"BRANCH_SEARCH: {out}", flush=True)
