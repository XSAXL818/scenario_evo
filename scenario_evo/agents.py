"""四个角色顺序协作；mock 使用显式脚本替身，不伪装成模型推理。"""
import json
from copy import deepcopy
from pathlib import Path
from .domain import INTERVENTIONS, Scenario


class AgentTeam:
    def __init__(self, client=None):
        self.client = client
        self.messages = []

    def call(self, role, context, scripted):
        answer = self.client.ask(role, context) if self.client else scripted
        self.messages.append(deepcopy({"role": role, "source": "llm" if self.client else "scripted_mock",
                              "input": context, "output": answer}))
        return answer

    def hypothesis(self, memory, round_id):
        answer = self.call("hypothesis", {"memory": memory, "round": round_id}, {
            "hypothesis": "前车急刹与主车响应延迟组合可能导致追尾；较早制动可能避免该结果。",
            "mechanism_family": "delayed_response_to_lead_braking"})
        if not isinstance(answer.get("hypothesis"), str) or not answer["hypothesis"].strip():
            raise ValueError("hypothesis 智能体缺少非空 hypothesis 文本")
        if answer.get("mechanism_family") != "delayed_response_to_lead_braking":
            raise ValueError("最小示例只支持 delayed_response_to_lead_braking 机制族")
        return answer

    def construct(self, hypothesis, parent, plan):
        template = dict(parent or Scenario().to_dict())
        for key, value in plan.get("changes", {}).items():
            template[key] = value
        answer = self.call("constructor", {"hypothesis": hypothesis, "template": template,
                           "instruction": "输出 scenario；字段完整、数值在给定范围内。", "bounds": {
                               "speed": [5, 22], "gap": [8, 40], "lead_brake_at": [1, 3],
                               "lead_decel": [3, 8], "ego_reaction": [0.2, 2], "ego_decel": [3, 8],
                               "horizon": [8, 12], "dt": [0.05, 0.05]}}, {"scenario": template})
        proposed = Scenario.from_dict(answer.get("scenario"))
        # 调度选定参数为硬约束；原始输出仍保留，避免悄悄忽略演化计划。
        scenario = Scenario.from_dict({**proposed.to_dict(), **plan.get("changes", {})})
        if proposed != scenario:
            self.messages.append({"role": "compiler", "source": "deterministic_plan_constraints",
                                  "proposed": proposed.to_dict(), "applied": scenario.to_dict(),
                                  "reason": "应用调度计划硬约束，原始 LLM 输出保留供审计"})
        if not scenario.lead_brakes:
            raise ValueError("候选场景必须包含前车制动；移除制动只用于对照")
        return scenario

    def analyze(self, scenario, outcome):
        answer = self.call("analyst", {"scenario": scenario.to_dict(), "outcome": outcome.summary(),
                           "allowed_interventions": list(INTERVENTIONS)}, {
            "hypothesis": "需要分别取消前车制动和缩短主车反应时间，检查碰撞结果是否改变。",
            "interventions": list(INTERVENTIONS)})
        items = answer.get("interventions")
        if not isinstance(items, list) or len(items) != 2 or set(items) != set(INTERVENTIONS):
            raise ValueError("分析智能体必须选择两个不同的允许干预")
        if not isinstance(answer.get("hypothesis"), str):
            raise ValueError("分析智能体缺少 hypothesis")
        return answer

    def schedule(self, scenario, evidence, memory):
        # mock 有意增加间距，测试当前机制在更宽间距下是否仍成立；不声称发现新机制。
        changes = {"gap": min(36.0, scenario.gap + 4), "ego_reaction": round(min(1.8, scenario.ego_reaction + 0.1), 3)}
        answer = self.call("scheduler", {"scenario": scenario.to_dict(), "evidence": evidence,
                           "memory": memory, "allowed_fields": ["gap", "ego_reaction"]}, {
            "action": "expand", "changes": changes,
            "reason": "扩大初始间距并增加响应延迟，探索该触发组合的邻近有效范围。"})
        if answer.get("action") not in ("expand", "refine", "stop"):
            raise ValueError("调度 action 必须为 expand/refine/stop")
        if not isinstance(answer.get("reason"), str):
            raise ValueError("调度智能体缺少 reason")
        edits = answer.get("changes", {})
        if not isinstance(edits, dict) or not set(edits) <= {"gap", "ego_reaction"}:
            raise ValueError("调度仅能修改 gap 和 ego_reaction")
        Scenario.from_dict({**scenario.to_dict(), **edits})
        return answer


class LayaScheduler:
    """可选：只在 LLM 给出的有效候选方案间选择，不判断碰撞或因果结论。"""
    def __init__(self, model_path, device):
        path = Path(model_path)
        if not path.is_dir() or not (path / "rl_agent_config.json").is_file():
            raise ValueError("LAYA_MODEL_PATH 必须是含 rl_agent_config.json 的本地权重目录")
        from laya import Agent
        self.agent = Agent(str(path.resolve()), device=device, backend="eager")

    def choose(self, plan, scenario, evidence):
        options = {
            "accept_llm": "Accept the proposed expansion and test a wider following gap.",
            "repeat_local": "Keep the same parameters to check reproducibility before expansion."}
        result = self.agent.predict(state=json.dumps({"collision": evidence["factual_collision"],
            "both_controls_safe": evidence["both_controls_safe"], "gap_m": scenario.gap,
            "proposed_gap_m": plan.get("changes", {}).get("gap", scenario.gap),
            "proposed_reaction_s": plan.get("changes", {}).get("ego_reaction", scenario.ego_reaction)}, ensure_ascii=True), questions={"next_step": {
                "type": "choice", "instructions": "Choose the next research testing step using the evidence.",
                "criteria": options}})
        item = result["answers"]["next_step"]
        choice = item.get("choice")
        if choice not in options:
            raise ValueError("Laya 返回了未知选项")
        if choice == "repeat_local":
            plan = {"action": "refine", "changes": {}, "reason": "Laya 选择重复局部场景"}
        return plan, {"source": "laya_actual_inference", "result": item,
                      "confidence_status": "not_calibrated_for_driving", "model_path": self.agent.model_id}
