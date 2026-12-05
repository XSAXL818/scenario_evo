import argparse
import copy
from collections import Counter
import importlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys
import traceback
from datetime import datetime
from .config import ROOT, load_env
from .pipeline import write_json
from .suite_domain import FAMILIES, ALL_FAMILIES, canonical_hash, deterministic_recipes, validate_recipe, validate_case
from .suite_export import export_case
from .suite_runtime import SuiteRuntime
from .experience import build_index, make_card, retrieve
from .interaction import recipe_preflight
from .knowledge_base import ingest_suite, promote_mechanism, search_kb


def run_campaign(args):
    selected = args.families or list(FAMILIES)
    supported = {family: ALL_FAMILIES[family] for family in selected}
    out = args.out or ROOT / "outputs" / datetime.now().strftime("suite_%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=False)
    runtime = SuiteRuntime()
    routes = runtime.discover()
    write_json(out / "map_catalog.json", {"map": runtime.map.name, "routes": routes})
    llm = None
    if args.mode == "llm":
        from .llm import ChatClient
        llm = ChatClient()
    manifest = {"schema": "carla-test-suite-v1", "mode": args.mode, "policy": runtime.policy,
        "map": runtime.map.name, "seed": args.seed, "planned_cases": args.count,
        "llm_model": llm.model if llm else None, "cases": [],
        "formats": ["scenario.json", "run.py", "result.json", "experience_index.json"],
        "status": "running"}
    manifest["supported_families"] = supported
    manifest["execution_requested"] = not args.compile_only
    if llm:
        prompt_snapshot = {role: (ROOT / "prompts" / f"campaign_{role}.txt").read_text(encoding="utf-8")
                           for role in ("planner", "constructor", "analyst", "scheduler")}
        write_json(out / "prompt_snapshot.json", prompt_snapshot)
        manifest["prompt_snapshot_hash"] = canonical_hash(prompt_snapshot)
    kb_path = args.knowledge_base or (ROOT / "knowledge_base")
    persistent_knowledge = search_kb(kb_path, limit=12) if (kb_path / "index.json").is_file() else {
        "schema": "carla-scenario-knowledge-base-v1", "mechanisms": [], "observations": []}
    # Retrieve task-relevant mechanisms; retain source coordinates only in artifacts.
    persistent_knowledge["mechanisms"] = [m for m in persistent_knowledge["mechanisms"] if m["family"] in supported]
    persistent_knowledge["observations"] = [o for o in persistent_knowledge["observations"] if o["family"] in supported]
    manifest["persistent_knowledge_base"] = str(kb_path) if (kb_path / "index.json").is_file() else None
    write_json(out / "knowledge_snapshot.json", persistent_knowledge)
    manifest["knowledge_snapshot_hash"] = canonical_hash(persistent_knowledge)
    write_json(out / "suite.json", manifest)
    memory, messages, results, seen, experience_cards = [], [], [], set(), []
    index = 0
    def checkpoint():
        write_json(out / "agent_messages.json", messages)
        write_json(out / "llm_usage.json", llm.records if llm else [])

    try:
        for batch_id in range((args.count + args.batch_size - 1) // args.batch_size):
            batch_start = len(results)
            batch_count = min(args.batch_size, args.count - index)
            defaults = deterministic_recipes(batch_count, args.seed + batch_id, selected)
            retrieved = retrieve(experience_cards, defaults)
            if llm:
                strategy_input = {"supported_families": supported, "memory": copy.deepcopy(memory),
                    "retrieved_experience": retrieved,
                    "persistent_knowledge": persistent_knowledge,
                    "policy": runtime.policy, "batch_size": batch_count,
                    "rule": "只变外部场景，禁止更改自车策略；数量足够时覆盖本任务全部 supported_families。"}
                strategy = llm.ask("campaign_planner", strategy_input)
                messages.append(copy.deepcopy({"role": "planner", "input": strategy_input, "output": strategy}))
                checkpoint()
                construction_input = {"strategy": strategy, "bounds": supported,
                    "count": batch_count, "examples": defaults, "memory": copy.deepcopy(memory),
                    "retrieved_experience": retrieved, "persistent_knowledge": persistent_knowledge,
                    "preflight_examples": [{"recipe": r, "assessment": recipe_preflight(r)} for r in defaults]}
                response = llm.ask("campaign_constructor", construction_input)
                messages.append(copy.deepcopy({"role": "constructor", "input": construction_input, "output": response}))
                checkpoint()
                recipes = response.get("recipes")
                if not isinstance(recipes, list) or len(recipes) != batch_count:
                    raise ValueError("构造器没有返回所需数量的 recipes；不会使用 mock 顶替")
            else:
                recipes = defaults
            for recipe in recipes:
                validate_recipe(recipe)
                if recipe["family"] not in supported:
                    raise ValueError("候选超出本任务场景族")
            write_json(out / f"batch_{batch_id + 1:03d}_preflight.json", [
                {"recipe": recipe, "assessment": recipe_preflight(recipe)} for recipe in recipes])
            # 校验全部候选再开始执行，避免半批无效结构。
            if batch_count >= len(supported) and set(x["family"] for x in recipes) != set(supported):
                raise ValueError("候选批次没有覆盖本任务的全部场景族")
            for recipe in recipes:
                case_id = f"case_{index + 1:06d}"
                route = routes[index % len(routes)]
                case = runtime.compile(recipe, route, case_id, args.seed + index)
                if case["content_hash"] in seen:
                    messages.append({"role": "deduplicator", "case": case_id, "status": "duplicate_rejected"})
                    index += 1
                    continue
                seen.add(case["content_hash"])
                folder = out / "cases" / case_id
                status = export_case(case, folder)
                if args.compile_only:
                    manifest["cases"].append({"id": case_id, "family": recipe["family"],
                        "path": f"cases/{case_id}/scenario.json", "hash": case["content_hash"],
                        "execution_status": "not_run", "valid": None, "failure_labels": [], "exports": status})
                    write_json(out / "suite.json", manifest)
                    index += 1
                    continue
                try:
                    result = runtime.run(case)
                except Exception as exc:
                    result = {"case_id": case_id, "content_hash": case["content_hash"],
                              "valid": False, "failure_labels": [],
                              "error_type": type(exc).__name__, "error": str(exc)}
                    (folder / "runtime_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                result["recipe"] = recipe
                write_json(folder / "result.json", result)
                results.append(result)
                experience_cards.append(make_card(case_id, recipe, result))
                manifest["cases"].append({"id": case_id, "family": recipe["family"],
                    "path": f"cases/{case_id}/scenario.json", "hash": case["content_hash"],
                    "valid": result["valid"], "failure_labels": result["failure_labels"], "exports": status})
                write_json(out / "suite.json", manifest)
                print(f"{case_id} {recipe['family']} valid={result['valid']} failures={result['failure_labels']}", flush=True)
                index += 1
            feedback = [{key: value for key, value in r.items() if key not in ["trace", "policy"]} for r in results[batch_start:]]
            if args.compile_only:
                continue
            if llm:
                analysis_input = {"results": feedback, "previous_memory": copy.deepcopy(memory),
                    "retrieved_experience": retrieved}
                analysis = llm.ask("campaign_analyst", analysis_input)
                messages.append(copy.deepcopy({"role": "analyst", "input": analysis_input, "output": analysis}))
                checkpoint()
                schedule_input = {"analysis": analysis, "results": feedback,
                    "supported_families": supported, "remaining": args.count - index,
                    "retrieved_experience": retrieved}
                schedule = llm.ask("campaign_scheduler", schedule_input)
                messages.append(copy.deepcopy({"role": "scheduler", "input": schedule_input, "output": schedule}))
                checkpoint()
            else:
                analysis, schedule = {"observations": feedback}, {"next": "continue diversity sampling"}
            memory.append({"batch": batch_id + 1, "observations": feedback, "analysis": analysis,
                           "next_strategy": schedule, "retrieved_experience": retrieved,
                           "new_experience_cards": experience_cards[batch_start:]})
            write_json(out / "memory.json", memory)
            write_json(out / "experience_index.json", build_index(experience_cards))
        manifest["status"] = "compiled_not_run" if args.compile_only else "complete"
    except Exception as exc:
        manifest.update({"status": "failed", "error_type": type(exc).__name__, "error": str(exc)})
        raise
    finally:
        write_json(out / "suite.json", manifest)
        write_json(out / "agent_messages.json", messages)
        write_json(out / "llm_usage.json", llm.records if llm else [])
    if args.compile_only:
        print(f"COMPILED_NOT_RUN: {out.resolve()}", flush=True)
        return
    labels = Counter(label for result in results if result["valid"] for label in result["failure_labels"])
    coverage = {"exported_cases": len(results), "valid_cases": sum(r["valid"] for r in results),
        "failure_cases": sum(bool(r["failure_labels"]) and r["valid"] for r in results),
        "families": dict(Counter(c["family"] for c in manifest["cases"])), "failure_labels": dict(labels),
        "policy_hashes": sorted({r["policy"]["source_sha256"] for r in results if "policy" in r}),
        "simulated_time_s": sum(r.get("simulated_time_s", 0) for r in results)}
    write_json(out / "coverage.json", coverage)
    write_json(out / "failure_index.json", [c for c in manifest["cases"] if c["valid"] and c["failure_labels"]])
    lines = ["# 固定策略批量场景测试报告", "", f"模式：{args.mode}；策略：BehaviorAgent normal（固定源码及配置）。", "",
        f"导出 {len(results)} 个案例，有效 {coverage['valid_cases']} 个，观察到失败标签的案例 {coverage['failure_cases']} 个。", "",
        "|案例|场景族|有效|失败标签|", "|---|---|---|---|"]
    lines += [f"|{c['id']}|{c['family']}|{c['valid']}|{', '.join(c['failure_labels']) or '无'}|" for c in manifest["cases"]]
    lines += ["", "每个案例以 scenario.json 描述场景，通过 cases/<id>/run.py 调用本项目 CARLA 运行时重放。正式产出为 JSON + Python。",
        "碰撞及越线是可观察事件；不代表已证明内部根因或自车责任。场景为已支持模板的具体化，不是开放式行为程序发现。", ""]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"SUITE: {out.resolve()}", flush=True)


def replay(args):
    case = validate_case(json.loads(args.case.read_text(encoding="utf-8")))
    runtime = SuiteRuntime()
    if getattr(args, "record", False):
        rec_dir = args.out or args.case.parent / datetime.now().strftime("record_%Y%m%d_%H%M%S")
        rec_dir.mkdir(parents=True, exist_ok=False)
        result = runtime.run(case, recording_dir=rec_dir, keep_frames=getattr(args, "keep_frames", False))
        write_json(rec_dir / "result.json", result)
        print(json.dumps({key: result[key] for key in ["case_id", "valid", "failure_labels", "progress_m", "video"]}, ensure_ascii=False))
        print(f"REPLAY_VIDEO: {(rec_dir / result['video']['file']).resolve()}")
        return
    result = runtime.run(case)
    output = args.out or args.case.parent / datetime.now().strftime("replay_%Y%m%d_%H%M%S_%f.json")
    if output.exists():
        raise FileExistsError("重放结果路径已存在")
    write_json(output, result)
    print(json.dumps({key: result[key] for key in ["case_id", "valid", "failure_labels", "progress_m"]}, ensure_ascii=False))
    print(f"REPLAY: {output.resolve()}")


def repeat_case(args):
    if not 1 <= args.runs <= 20:
        raise ValueError("重复次数必须在 1..20")
    case = validate_case(json.loads(args.case.read_text(encoding="utf-8")))
    output = args.out or args.case.parent / datetime.now().strftime("repeat_%Y%m%d_%H%M%S")
    output.mkdir(parents=True, exist_ok=False)
    runs_dir = output / "runs"
    runs_dir.mkdir()
    runtime = SuiteRuntime()
    results = []
    for index in range(1, args.runs + 1):
        result = runtime.run(case)
        write_json(runs_dir / f"run_{index:02d}.json", result)
        results.append(result)
        print(f"run={index} valid={result['valid']} collision={result['collision']} failures={result['failure_labels']}", flush=True)
    collision_flags = [r["valid"] and r["collision"] for r in results]
    valid_flags = [r["valid"] for r in results]
    labels = Counter(label for r in results if r["valid"] for label in r["failure_labels"])
    if all(collision_flags):
        classification = "stable_failure_at_this_repeat_count"
    elif any(collision_flags):
        classification = "flaky_failure"
    else:
        classification = "not_observed_in_repeats"
    summary = {"case_id": case["id"], "content_hash": case["content_hash"], "runs": len(results),
        "valid_runs": sum(valid_flags), "collision_runs": sum(collision_flags),
        "collision_rate": sum(collision_flags) / len(results),
        "collision_scope": "ego_only_legacy_field",
        "any_collision_runs": sum(bool(r.get("any_collision", r["collision"])) for r in results),
        "background_pair_collision_runs": sum(bool(r.get("background_pair_collision")) for r in results),
        "failure_labels": dict(labels), "classification": classification,
        "min_clearance_range_m": [min(r["min_clearance_proxy_m"] for r in results),
                                  max(r["min_clearance_proxy_m"] for r in results)],
        "policy": runtime.policy}
    write_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"REPEAT: {output.resolve()}")


def replay_suite(args):
    suite_path = args.suite.resolve()
    manifest = json.loads(suite_path.read_text(encoding="utf-8"))
    output = args.out or suite_path.parent / datetime.now().strftime("replay_suite_%Y%m%d_%H%M%S")
    output.mkdir(parents=True, exist_ok=False)
    results_dir = output / "results"
    results_dir.mkdir()
    runtime = SuiteRuntime()
    results = []
    for entry in manifest["cases"]:
        case_path = suite_path.parent / entry["path"]
        case = validate_case(json.loads(case_path.read_text(encoding="utf-8")))
        if case["id"] != entry["id"] or case["content_hash"] != entry["hash"]:
            raise ValueError(f"案例索引不一致：{entry['id']}")
        result = runtime.run(case)
        write_json(results_dir / f"{case['id']}.json", result)
        results.append(result)
        print(f"{case['id']} {case['recipe']['family']} valid={result['valid']} failures={result['failure_labels']}", flush=True)
    labels = Counter(label for result in results if result["valid"] for label in result["failure_labels"])
    coverage = {"replayed_cases": len(results), "valid_cases": sum(r["valid"] for r in results),
        "any_collision_cases": sum(bool(r.get("any_collision", r.get("collision"))) for r in results),
        "background_pair_collision_cases": sum(bool(r.get("background_pair_collision")) for r in results),
        "failure_cases": sum(bool(r["failure_labels"]) and r["valid"] for r in results),
        "families": dict(Counter(json.loads((suite_path.parent / entry["path"]).read_text(encoding="utf-8"))["recipe"]["family"] for entry in manifest["cases"])),
        "failure_labels": dict(labels), "policy_hashes": sorted({r["policy"]["source_sha256"] for r in results if "policy" in r}),
        "simulated_time_s": sum(r.get("simulated_time_s", 0) for r in results)}
    write_json(output / "coverage.json", coverage)
    failures = []
    for entry, result in zip(manifest["cases"], results):
        if result["valid"] and result["failure_labels"]:
            failures.append({**entry, "valid": result["valid"], "failure_labels": result["failure_labels"],
                             "result_path": f"results/{result['case_id']}.json"})
    write_json(output / "failure_index.json", failures)
    lines = ["# 固定策略场景集独立重放", "", f"来源：{suite_path}", "",
        f"重放 {len(results)} 个案例，有效 {coverage['valid_cases']} 个，失败 {coverage['failure_cases']} 个。", "",
        "|案例|场景族|有效|失败标签|", "|---|---|---|---|"]
    lines += [f"|{r['case_id']}|{case['recipe']['family']}|{r['valid']}|{', '.join(r['failure_labels']) or '无'}|"
              for case, r in zip([json.loads((suite_path.parent / e["path"]).read_text(encoding="utf-8")) for e in manifest["cases"]], results)]
    lines += ["", "重放使用当前代码，但固定原案例的 JSON、路线与执行预算。", ""]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"REPLAY_SUITE: {output.resolve()}", flush=True)


def record_videos(args):
    suite_path = args.suite.resolve()
    manifest = json.loads(suite_path.read_text(encoding="utf-8"))
    requested = None if args.cases == "all" else {item.strip() for item in args.cases.split(",") if item.strip()}
    entries = [entry for entry in manifest["cases"] if requested is None or entry["id"] in requested]
    if requested is not None and {entry["id"] for entry in entries} != requested:
        raise ValueError("--cases 包含索引中不存在的案例")
    output = args.out or suite_path.parent / datetime.now().strftime("videos_%Y%m%d_%H%M%S")
    output.mkdir(parents=True, exist_ok=False)
    runtime = SuiteRuntime()
    results = []
    for entry in entries:
        case = validate_case(json.loads((suite_path.parent / entry["path"]).read_text(encoding="utf-8")))
        if case["id"] != entry["id"] or case["content_hash"] != entry["hash"]:
            raise ValueError(f"案例索引不一致：{entry['id']}")
        case_dir = output / case["id"]
        result = runtime.run(case, recording_dir=case_dir)
        write_json(case_dir / "result.json", result)
        results.append(result)
        print(f"{case['id']} video={case_dir / (case['id'] + '.mp4')} ego_collision={result['collision']} any_collision={result.get('any_collision')}", flush=True)
    write_json(output / "recording_manifest.json", {"source_suite": str(suite_path),
        "policy": runtime.policy, "cases": [{"id": r["case_id"], "video": f"{r['case_id']}/{r['video']['file']}",
            "frames": r["video"]["frames"], "collision": r["collision"],
            "valid": r["valid"], "ego_collision": r["collision"],
            "any_collision": r.get("any_collision"), "background_pair_collision": r.get("background_pair_collision"),
            "failure_labels": r["failure_labels"]} for r in results]})
    print(f"VIDEOS: {output.resolve()}", flush=True)


def doctor(check_carla=False):
    import importlib.metadata
    from agents.navigation.behavior_agent import BehaviorAgent
    report = {"python": sys.version, "packages": {}, "scenario_formats": ["scenario.json", "run.py"],
              "policy": None, "carla": None}
    for name in ["carla", "numpy", "PIL"]:
        try:
            report["packages"][name] = {"version": importlib.metadata.version(name),
                                        "path": str(importlib.util.find_spec(name.replace("-", "_")).origin)}
        except (importlib.metadata.PackageNotFoundError, AttributeError):
            report["packages"][name] = {"installed": False}
    import carla
    report["packages"]["carla"]["module_path"] = carla.__file__
    if check_carla:
        runtime = SuiteRuntime()
        report["policy"] = runtime.policy
        report["carla"] = {"connected": True, "server": runtime.client.get_server_version(),
                           "map": runtime.map.name, "vehicles": len(runtime.world.get_actors().filter("vehicle.*")),
                           "synchronous": runtime.world.get_settings().synchronous_mode}
    print(json.dumps(report, ensure_ascii=False, indent=2))


def knowledge_base_command(args):
    if args.kb_action == "ingest":
        result = ingest_suite(args.suite, args.kb)
    elif args.kb_action == "search":
        result = search_kb(args.kb, family=args.family, mechanism=args.mechanism,
                           policy=args.policy, map_name=args.map_name,
                           status=args.status, limit=args.limit)
    else:
        result = promote_mechanism(args.mechanism_id, args.status, args.kb)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main(argv=None):
    load_env()
    parser = argparse.ArgumentParser(description="固定策略场景批量生成 / 重放")
    sub = parser.add_subparsers(dest="command", required=True)
    generate = sub.add_parser("generate")
    generate.add_argument("--mode", choices=["mock", "llm"], default="mock")
    generate.add_argument("--count", type=int, default=9)
    generate.add_argument("--batch-size", type=int, default=3)
    generate.add_argument("--seed", type=int, default=42)
    generate.add_argument("--families", nargs="+", choices=list(ALL_FAMILIES),
                          help="本任务场景族；默认保留三类单背景车。多车首版选择 brake_then_merge")
    generate.add_argument("--compile-only", action="store_true",
                          help="连接 CARLA 发现道路并导出案例，不生成演员；没有仿真结果或反馈")
    generate.add_argument("--out", type=Path)
    generate.add_argument("--knowledge-base", type=Path,
                          help="可选永久知识库目录；仅作为当前任务的机制先验")
    again = sub.add_parser("replay")
    again.add_argument("--case", required=True, type=Path)
    again.add_argument("--out", type=Path)
    again.add_argument("--record", action="store_true", help="在 CARLA 重放时挂载相机并录制 MP4 视频")
    again.add_argument("--keep-frames", action="store_true", help="录制视频时保留原始 PNG 帧以便提取关键帧拼图")
    repeats = sub.add_parser("repeat")
    repeats.add_argument("--case", required=True, type=Path)
    repeats.add_argument("--runs", type=int, default=3)
    repeats.add_argument("--out", type=Path)
    rerun = sub.add_parser("replay-suite")
    rerun.add_argument("--suite", required=True, type=Path)
    rerun.add_argument("--out", type=Path)
    record = sub.add_parser("record")
    record.add_argument("--suite", required=True, type=Path)
    record.add_argument("--cases", default="all", help="all 或逗号分隔的 case id")
    record.add_argument("--out", type=Path)
    check = sub.add_parser("doctor")
    check.add_argument("--check-carla", action="store_true")
    branch = sub.add_parser("branch", help="停车节点在线生成三提案，最多重跑两分支；深度固定为1")
    branch.add_argument("--case", type=Path, required=True)
    branch.add_argument("--out", type=Path, required=True)
    branch.add_argument("--mode", choices=["llm", "proposals"], default="llm")
    branch.add_argument("--proposals", type=Path, help="仅接口/执行调试，读取显式候选文件；不冒充LLM")
    branch.add_argument("--duration", type=float, default=10)
    branch.add_argument("--record", action="store_true")
    branch.add_argument("--knowledge-base", type=Path)
    branch.add_argument("--objective", help="本次希望探索的交通变化；在线模型决定角色动作、时序与候选")
    online=sub.add_parser('online',help='双背景车前缀后周期在线决策，保存无模型重放流')
    online.add_argument('--case',type=Path,required=True)
    online.add_argument('--out',type=Path,required=True)
    online.add_argument('--mode',choices=['llm','rule','random','cooperate'],default='llm')
    online.add_argument('--interval',type=float,choices=[0.5,1.0,2.0],default=1.0)
    online.add_argument('--duration',type=float,default=8)
    online.add_argument('--task',choices=['safety','comfort','balanced'],default='comfort')
    online.add_argument('--max-requests',type=int,default=20)
    online.add_argument('--max-tokens',type=int,default=60000)
    online.add_argument('--output-tokens',type=int,default=1024)
    online.add_argument('--reasoning-effort',choices=['auto','default','none','low','high','max'],default='auto',
        help='auto: 官方DeepSeek紧凑周期请求关闭推理，其他服务保持默认；不影响原有批量生成')
    online.add_argument('--wall-budget',type=float,default=900)
    online.add_argument('--record',action='store_true')
    online.add_argument('--start-mode',choices=['stopped','events_complete'],default='stopped',
        help='stopped: 三车持续低速后接管；events_complete: 前缀事件完成后立即在线，可在运动中接管')
    online.add_argument('--feedback',choices=['full','none'],default='full',
        help='none: 消融条件，请求里去掉实测指标与判据，只保留场景状态和自身历史命令')
    online.add_argument('--objective',choices=['degrade','monotone','avoidable'],default='degrade',
        help='monotone: 每周期必须比上一周期更差；avoidable: 只奖励自车本可避免却没有避免的冲突（策略失误）')
    online.add_argument('--temperature',type=float,default=None,
        help='未指定时沿用服务商默认；实际生效值写入 manifest 与 llm_usage')
    online.add_argument('--rule',choices=['none','hold_red_nearest'],default='none',
        help='规则维度：把自车路线前方最近的信号灯冻结为红灯，并测量是否越线')
    online.add_argument('--seed',type=int,default=0,
        help='--mode random 的采样种子；llm/rule 不使用')
    periodic_repeats=sub.add_parser('repeat-online',help='无模型重放完整周期案例并核查指标稳定性')
    periodic_repeats.add_argument('--case',type=Path,required=True)
    periodic_repeats.add_argument('--out',type=Path,required=True)
    periodic_repeats.add_argument('--runs',type=int,default=3)
    search = sub.add_parser("search", help="给定主车策略，自动搜出它在危险轴上的失败区间")
    search.add_argument("--behavior", default="normal",
                        choices=["normal", "cautious", "aggressive"],
                        help="主车策略档位；不同档位的失败区间不同")
    search.add_argument("--sut", default="BehaviorAgent",
                        help="被测主车适配器（BehaviorAgent / SpeedingBehaviorAgent / "
                             "LatAwareBehaviorAgent）")
    search.add_argument("--sut-kwargs", default=None,
                        help="SUT 构造参数 JSON，例如 '{\"brake_level\": 0.9}'")
    search.add_argument("--perception", default="ground_truth",
                        choices=["ground_truth", "los_occluded"],
                        help="主车感知模式：ground_truth(上帝视角全局真值) / los_occluded(几何视线射线遮挡过滤)")
    search.add_argument("--template", type=Path,
                        default=Path("outputs/cutin_batch/cases/case_000001/scenario.json"),
                        help="作为搜索起点的已编译案例")
    search.add_argument("--family", choices=list(ALL_FAMILIES), default=None,
                        help="直接按场景族在当前地图即时编译模板并搜索（无需预先准备 template JSON）")
    search.add_argument("--lo", type=float, default=3.0)
    search.add_argument("--hi", type=float, default=9.0)
    search.add_argument("--steps", type=int, default=7)
    search.add_argument("--warmup", type=float, default=4.0)
    search.add_argument("--target-speed", type=float, default=7.0)
    search.add_argument("--axis", default="trigger_at_s",
                        help="要搜索的连续参数轴（如 trigger_at_s, npc_speed, trigger_distance）")
    search.add_argument("--strategy", default="guided",
                        choices=["guided", "grid", "random"],
                        help="等预算搜索策略：guided(粗扫+连续引导加密+边界二分) / grid(均匀网格) / random(均匀随机)")
    search.add_argument("--budget", type=int, default=None,
                        help="可选总仿真预算上限（用于等预算基线对比）")
    search.add_argument("--seed", type=int, default=42,
                        help="random 搜索策略的随机种子")
    search.add_argument("--axis-y", default=None,
                        help="可选的第二条耦合搜索参数轴（指定后启用 search_2d 二维相图搜索）")
    search.add_argument("--lo-y", type=float, default=0.0,
                        help="第二条搜索轴下界")
    search.add_argument("--hi-y", type=float, default=10.0,
                        help="第二条搜索轴上界")
    search.add_argument("--steps-y", type=int, default=3,
                        help="第二条搜索轴粗网格步数（默认 3）")
    search.add_argument("--out", type=Path)
    report_cmd = sub.add_parser("report", help="从仿真结果生成统一缺陷卡片与三层带分母覆盖度报告（不连接 CARLA）")
    report_cmd.add_argument("--scan-root", type=Path, default=None,
                            help="要扫描的根目录（默认 outputs/）")
    report_cmd.add_argument("--defect-out", type=Path, default=None,
                            help="缺陷卡片输出 JSON 路径")
    report_cmd.add_argument("--coverage-out", type=Path, default=None,
                            help="覆盖度报告输出 JSON 路径")
    pf_cmd = sub.add_parser("profile-figure",
                            help="生成论文主图：三档 2D 相图 + 两个互补格点的 N=5 统计（不连接 CARLA）")
    pf_cmd.add_argument("--out", type=Path, default=None, help="PNG 输出路径")
    pf_cmd.add_argument("--lang", choices=["zh", "en"], default="zh",
                        help="图中文字语言（英文投稿用 en）")
    ro_cmd = sub.add_parser("rollout-check",
                            help="离线轨迹反事实回放，交叉验证单帧闭式判据（不连接 CARLA）")
    ro_cmd.add_argument("--scan-root", type=Path, default=None, help="扫描根目录（默认 outputs/）")
    ro_cmd.add_argument("--all-datasets", action="store_true",
                        help="扫描全部目录而非仅正式实验目录")
    ro_cmd.add_argument("--out", type=Path, default=None, help="明细输出 JSON 路径")
    vis_cmd = sub.add_parser("visualize", help="将仿真结果与二维搜索结果渲染为论文级时空诊断图、CARLA关键帧拼图和相图")
    vis_cmd.add_argument("--result", type=Path, default=None, help="单个场景的 result.json 路径")
    vis_cmd.add_argument("--case", type=Path, default=None, help="可选的 scenario.json 路径")
    vis_cmd.add_argument("--phase-json", type=Path, default=None, help="二维耦合搜索结果 search_2d.json 路径")
    vis_cmd.add_argument("--out", type=Path, default=None, help="图像输出目录（默认 outputs/figures）")
    recovery = sub.add_parser("recovery-audit", help="从已有场景与结果轨迹复算排队恢复指标；不连接 CARLA/LLM")
    recovery.add_argument("--pair", action="append", nargs=2, metavar=("SCENARIO", "RESULT"), type=Path, required=True)
    recovery.add_argument("--out", type=Path, required=True)
    reanalysis = sub.add_parser("recovery-reanalyze", help="复制已完成分支集并复算循环诊断；保留原始结果，不连接 CARLA/LLM")
    reanalysis.add_argument("--suite", type=Path, required=True)
    reanalysis.add_argument("--out", type=Path, required=True)
    kb = sub.add_parser("kb", help="管理跨任务永久场景知识库")
    kb_sub = kb.add_subparsers(dest="kb_action", required=True)
    kb_ingest = kb_sub.add_parser("ingest", help="导入一个已完成的 suite.json")
    kb_ingest.add_argument("--suite", required=True, type=Path)
    kb_ingest.add_argument("--kb", type=Path)
    kb_search = kb_sub.add_parser("search", help="检索抽象交互机制和原始观察")
    kb_search.add_argument("--kb", type=Path)
    kb_search.add_argument("--family")
    kb_search.add_argument("--mechanism")
    kb_search.add_argument("--policy")
    kb_search.add_argument("--map", dest="map_name")
    kb_search.add_argument("--status", choices=["candidate", "repeated", "corroborated", "reusable", "retired"])
    kb_search.add_argument("--limit", type=int, default=10)
    kb_promote = kb_sub.add_parser("promote", help="人工更新机制卡片状态")
    kb_promote.add_argument("--mechanism-id", required=True)
    kb_promote.add_argument("--status", required=True,
                            choices=["candidate", "repeated", "corroborated", "reusable", "retired"])
    kb_promote.add_argument("--kb", type=Path)
    args = parser.parse_args(argv)
    if args.command == "generate" and not (1 <= args.count <= 300 and 1 <= args.batch_size <= 12):
        parser.error("count 1..300，batch-size 1..12")
    if args.command == "branch" and (not 6 <= args.duration <= 12 or (args.mode == "proposals" and args.proposals is None)):
        parser.error("branch duration 6..12；proposals 模式须提供候选文件")
    if args.command == "branch" and args.objective is not None and not 1 <= len(args.objective) <= 1000:
        parser.error("objective 须为 1..1000 字符")
    try:
        if args.command == "generate":
            run_campaign(args)
        elif args.command == "replay":
            replay(args)
        elif args.command == "repeat":
            repeat_case(args)
        elif args.command == "replay-suite":
            replay_suite(args)
        elif args.command == "record":
            record_videos(args)
        elif args.command == "kb":
            knowledge_base_command(args)
        elif args.command == "branch":
            from .branch_campaign import run_branches
            run_branches(args)
        elif args.command == 'online':
            if not (1<=args.max_requests<=100 and 1000<=args.max_tokens<=500000 and 512<=args.output_tokens<=4096 and 30<=args.wall_budget<=3600):
                raise ValueError('在线预算参数越界')
            from .periodic_campaign import run_online
            run_online(args)
        elif args.command == 'repeat-online':
            if not 2<=args.runs<=10:raise ValueError('重复次数须为2..10')
            from .periodic_validation import repeat_online
            repeat_online(args)
        elif args.command == "search":
            if not (0.0 <= args.lo < args.hi <= 50.0 and 3 <= args.steps <= 60):
                raise ValueError('搜索范围或步数越界')
            from .generator import run_search
            run_search(args)
        elif args.command == "report":
            from .report import run_report
            run_report(args)
        elif args.command == "visualize":
            from .visualize import run_visualize
            run_visualize(args)
        elif args.command == "profile-figure":
            from .visualize import run_profile_figure
            run_profile_figure(args)
        elif args.command == "rollout-check":
            from .rollout import run_rollout_check
            run_rollout_check(args)
        elif args.command == "recovery-audit":
            from .queue_recovery import audit_files
            report = audit_files(args.pair, args.out)
            for run in report['runs']:
                assessment = run['assessment']
                print(run['result']['path'], assessment['status'], assessment['latency_from_onset_s'], flush=True)
            print(f"RECOVERY_AUDIT: {args.out.resolve()}")
        elif args.command == "recovery-reanalyze":
            from .queue_recovery import export_suite_reanalysis
            print(f"REANALYZED_SUITE: {export_suite_reanalysis(args.suite, args.out).resolve()}")
        else:
            doctor(args.check_carla)
        return 0
    except Exception as exc:
        print(f"FAILED {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
