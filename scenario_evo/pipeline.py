import csv
import json
import platform
import sys
from datetime import datetime
from pathlib import Path
from .domain import intervene


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def assess(factual, controls):
    complete = factual.completed and all(c.completed for c in controls.values())
    both_safe = complete and all(not c.collision for c in controls.values())
    supported = factual.collision and both_safe
    return {"factual_collision": factual.collision, "all_completed": complete,
            "both_controls_safe": both_safe,
            "interventions": {name: {"collision": c.collision, "min_gap_m": c.min_gap_m}
                              for name, c in controls.items()},
            "status": "supported_in_this_setup" if supported else "not_supported_in_this_setup",
            "interpretation": "本配置支持前车制动和延迟反应的联合触发解释" if supported else "当前对照不足以支持该联合解释",
            "limitation": "单次有限干预证据，不证明普遍因果关系；提早制动成功不等于证明原 ADS 内部根因"}


def run_pipeline(team, simulator, out, rounds=3, laya=None, mode="mock"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "manifest.json", {"started_at": datetime.now().astimezone().isoformat(),
        "mode": mode, "backend": simulator.name, "scheduler": "laya_assisted" if laya else "llm" if team.client else "scripted_mock",
        "python": sys.version, "platform": platform.platform(), "requested_rounds": rounds,
        "model": team.client.model if team.client else None,
        "research_status": "engineering_prototype_not_paper_results"})
    memory, parent, plan, rows = [], None, {"changes": {}}, []
    try:
        for iteration in range(1, rounds + 1):
            folder = out / f"round_{iteration:02d}"
            folder.mkdir()
            hypothesis = team.hypothesis(memory, iteration)
            scenario = team.construct(hypothesis, parent, plan)
            write_json(folder / "scenario.json", scenario.to_dict())
            factual = simulator.run(scenario)
            write_json(folder / "factual.json", {"summary": factual.summary(), "trace": factual.trace})
            analysis = team.analyze(scenario, factual)
            controls = {}
            for name in analysis["interventions"]:
                modified = intervene(scenario, name)
                controls[name] = simulator.run(modified)
                write_json(folder / (name + ".json"), {"scenario": modified.to_dict(),
                    "summary": controls[name].summary(), "trace": controls[name].trace})
            evidence = assess(factual, controls)
            write_json(folder / "evidence.json", evidence)
            # 保存不支持结论的尝试；不把所有碰撞自动晋升为机制知识。
            memory.append({"round": iteration, "mechanism_family": hypothesis["mechanism_family"],
                "scenario": scenario.to_dict(), "evidence": evidence,
                "artifact": f"round_{iteration:02d}/evidence.json"})
            plan = team.schedule(scenario, evidence, memory)
            if laya is not None and plan["action"] != "stop":
                plan, decision = laya.choose(plan, scenario, evidence)
                team.messages.append({"role": "laya_scheduler", **decision})
            write_json(folder / "next_plan.json", plan)
            parent = scenario.to_dict()
            rows.append({"round": iteration, "gap_m": scenario.gap, "reaction_s": scenario.ego_reaction,
                "factual_collision": factual.collision,
                "no_brake_collision": controls["remove_lead_brake"].collision,
                "early_response_collision": controls["shorten_ego_reaction"].collision,
                "evidence": evidence["status"], "rollouts": 3,
                "simulation_time_s": sum(x.trace[-1]["time_s"] for x in [factual, *controls.values()]),
                "wall_time_s": sum(x.wall_time_s for x in [factual, *controls.values()])})
            write_json(out / "memory.json", memory)
            print(f"round={iteration} gap={scenario.gap} reaction={scenario.ego_reaction} collision={factual.collision} evidence={evidence['status']}")
            if plan["action"] == "stop":
                break
    except Exception as exc:
        # 异常详情只在终端由 CLI 展示；不写入潜在包含密钥的第三方异常文本。
        write_json(out / "error.json", {"type": type(exc).__name__, "state": "incomplete"})
        raise
    finally:
        write_json(out / "agent_messages.json", team.messages)
        write_json(out / "llm_usage.json", team.client.records if team.client else [])
    with (out / "summary.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    summary = ["# 示例运行报告", "", f"- 模式：{mode}", f"- 仿真后端：{simulator.name}",
        f"- 完成轮次：{len(rows)}；仿真次数（含对照）：{3 * len(rows)}", "",
        "|轮次|间距 m|响应延迟 s|事实碰撞|取消前车制动碰撞|提早响应碰撞|证据|",
        "|---|---|---|---|---|---|---|"]
    summary += [f"|{r['round']}|{r['gap_m']}|{r['reaction_s']:.2f}|{r['factual_collision']}|{r['no_brake_collision']}|{r['early_response_collision']}|{r['evidence']}|" for r in rows]
    summary += ["", "本报告用于工程闭环验证。mock 为脚本角色，toy 为简化一维模型；即使结果支持，也不能据此宣称真实 ADS 缺陷、因果发现或论文方法优越性。", "每个对照只改变一个明确变量；记忆同时保留支持与不支持的结果。示例只演化一个预设机制族的参数，并未实现开放式失效机制发现。", ""]
    (out / "report.md").write_text("\n".join(summary), encoding="utf-8")
    return rows
