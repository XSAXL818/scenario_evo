"""One event-driven fork, bounded proposals, and auditable prefix replay.

No world cloning: each branch reaches its own observed stop gate and compares
against the proposal state. LLM runs while synchronous simulation is paused.
"""
import copy
import math
import re
from .suite_domain import canonical_hash


CAPABILITIES = {
    "hold": "保持停车直到替换；达到低速记 reached，不自动释放",
    "brake": "指定踏板制动直到替换；停车后仍保持制动",
    "cruise": "沿当前编译车道行驶到速度上限，受背景避碰约束",
    "follow": "沿当前编译车道跟车，speed_mps 为上限，受背景避碰约束",
}


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("分支数值超出允许范围")


def command_tick(delay):
    # Cases are validated at dt=0.05; advance() uses a 1e-9 s tolerance.
    return max(0, math.ceil((delay - 1e-9) / 0.05))


def validate_proposal(proposal, actor_ids, duration):
    if not isinstance(proposal, dict) or set(proposal) != {"id", "intent", "observation_target", "commands"}:
        raise ValueError("候选字段须为 id/intent/observation_target/commands")
    if not isinstance(proposal["id"], str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", proposal["id"]):
        raise ValueError("候选 id 无效")
    for key in ("intent", "observation_target"):
        if not isinstance(proposal[key], str) or not 1 <= len(proposal[key]) <= 1000:
            raise ValueError("缺少有限长度的候选意图或观察目标")
    commands = proposal["commands"]
    if not isinstance(commands, list) or not 1 <= len(commands) <= 12:
        raise ValueError("每候选须 1..12 条动作")
    seen = set()
    initial = set()
    for command in commands:
        if not isinstance(command, dict) or set(command) != {"actor", "after_s", "action"}:
            raise ValueError("动作字段须为 actor/after_s/action")
        if command["actor"] not in actor_ids:
            raise ValueError("禁止操作 ego 或未知角色")
        number(command["after_s"], 0, duration - 1)
        slot = (command["actor"], command_tick(command["after_s"]))
        if slot in seen:
            raise ValueError("同一角色同一时刻动作冲突")
        seen.add(slot)
        if command["after_s"] == 0:
            initial.add(command["actor"])
        action = command["action"]
        if not isinstance(action, dict):
            raise ValueError("action 必须为对象")
        kind = action.get("type")
        if kind == "hold" and set(action) == {"type"}:
            continue
        if kind == "brake" and set(action) == {"type", "value"}:
            number(action["value"], 0.2, 1)
        elif kind in ("cruise", "follow") and set(action) == {"type", "speed_mps"}:
            number(action["speed_mps"], 0.5, 10)
        else:
            raise ValueError("不支持的后续动作或越权字段")
    if initial != set(actor_ids):
        raise ValueError("分叉时须显式指定每辆背景车的动作")
    return proposal


def proposal_signature(proposal):
    # cruise and follow share the same guarded controller in this first version.
    commands = []
    for command in proposal["commands"]:
        action = command["action"]
        drive = action["type"] in ("cruise", "follow")
        commands.append((command_tick(command["after_s"]), command["actor"], "follow" if drive else "brake",
                         float(action["speed_mps"] if drive else action.get("value", 1))))
    return canonical_hash(sorted(commands))


def select_proposals(proposals, actor_ids, duration, limit=2):
    valid, audit, signatures, ids = [], [], set(), set()
    for proposal in proposals:
        pid = proposal.get("id") if isinstance(proposal, dict) else None
        try:
            validate_proposal(proposal, actor_ids, duration)
            if pid in ids:
                raise ValueError("候选 id 重复")
            ids.add(pid)
            signature = proposal_signature(proposal)
            if signature in signatures:
                audit.append({"id": pid, "status": "rejected", "reason": "duplicate_executable_commands"})
                continue
            signatures.add(signature)
            valid.append(copy.deepcopy(proposal))
        except (ValueError, TypeError, KeyError) as exc:
            audit.append({"id": pid, "status": "rejected", "reason": str(exc)})
    # No uncalibrated risk score: preserve model order under a two-branch budget.
    selected = valid[:limit]
    for i, proposal in enumerate(valid):
        audit.append({"id": proposal["id"], "status": "selected" if i < limit else "deferred",
            "reason": "valid_distinct_candidate_in_model_order" if i < limit else "execution_budget_limit_not_evidence_of_safety"})
    return selected, audit


class StopGate:
    """Stop detection with an optional hysteresis band.

    The v2 gate used a single 0.35 m/s threshold, so one frame of noise above it
    reset the dwell clock and moved the gate by a whole second. v3 passes
    leave_speed > enter_speed, which keeps the dwell running through small blips.
    """

    def __init__(self, dwell_s=1.0, enter_speed=0.35, leave_speed=None):
        self.dwell_s = dwell_s
        self.enter_speed = enter_speed
        self.leave_speed = enter_speed if leave_speed is None else leave_speed
        self.since = None
        self.stopped = False

    def slowest_speed(self, ego_speed, states):
        return max([ego_speed] + [s["speed_mps"] for s in states.values()])

    def satisfied(self, ego_speed, states, events_complete):
        """Pure predicate; does not advance the dwell clock."""
        limit = self.leave_speed if self.stopped else self.enter_speed
        return events_complete and self.slowest_speed(ego_speed, states) <= limit

    def ready(self, time_s, ego_speed, states, events_complete):
        self.stopped = self.satisfied(ego_speed, states, events_complete)
        if not self.stopped:
            self.since = None
            return False
        if self.since is None:
            self.since = time_s
        return time_s - self.since >= self.dwell_s - 1e-9


def compare_states(reference, observed, tolerances=None):
    limits = tolerances or {"position_m": 1.5, "speed_mps": 0.5, "yaw_deg": 10.0, "time_s": 1.0}
    changes = {}
    for aid, source in reference["vehicles"].items():
        current = observed["vehicles"].get(aid)
        if current is None:
            return {"within_tolerance": False, "reason": "missing_actor", "actor": aid}
        changes[aid] = {"position_m": math.hypot(source["x"] - current["x"], source["y"] - current["y"]),
                        "speed_mps": abs(source["speed_mps"] - current["speed_mps"]),
                        "yaw_deg": abs((source["yaw_deg"] - current["yaw_deg"] + 180) % 360 - 180)}
    dt = abs(reference["time_s"] - observed["time_s"])
    within = dt <= limits["time_s"] and all(v <= limits[key] for values in changes.values() for key, v in values.items())
    return {"within_tolerance": within, "deltas": changes, "time_delta_s": dt,
            "tolerances": limits, "scope": "observable_state_only_not_full_simulator_snapshot"}


class ActionLifecycle:
    """One active target per NPC; reached != released; replacements cancel targets."""
    def __init__(self, proposal, started_at):
        self.commands = sorted(copy.deepcopy(proposal["commands"]), key=lambda c: c["after_s"])
        self.started_at = started_at
        self.applied = set()
        self.active = {}
        self.log = []
        self.reached = set()

    def advance(self, time_s, states):
        elapsed = time_s - self.started_at
        for index, command in enumerate(self.commands):
            if index in self.applied or command["after_s"] > elapsed + 1e-9:
                continue
            aid = command["actor"]
            if aid in self.active:
                old = self.active[aid]
                self.log.append({"time_s": time_s, "actor": aid, "command_index": old["index"],
                    "state": "released" if old["index"] in self.reached else "cancelled", "reason": "replaced"})
            self.active[aid] = {"index": index, "action": command["action"]}
            self.applied.add(index)
            self.log.append({"time_s": time_s, "actor": aid, "command_index": index, "state": "started", "action": command["action"]})
        for aid, value in self.active.items():
            action, index = value["action"], value["index"]
            speed = states[aid]["speed_mps"]
            reached = speed <= 0.35 if action["type"] in ("hold", "brake") else speed >= min(1, action["speed_mps"] * 0.5)
            if reached and index not in self.reached:
                self.reached.add(index)
                self.log.append({"time_s": time_s, "actor": aid, "command_index": index, "state": "reached"})

    def finish(self, time_s, reason="observation_budget_end"):
        for aid, value in self.active.items():
            self.log.append({"time_s": time_s, "actor": aid, "command_index": value["index"],
                             "state": "released" if value["index"] in self.reached else "cancelled", "reason": reason})


def validate_continuation(case):
    c = case["continuation"]
    if set(c) != {"schema", "reference_state", "proposal", "duration_s", "tolerances"} or c["schema"] != "carla-branch-continuation-v1":
        raise ValueError("不支持的 continuation")
    number(c["duration_s"], 6, 12)
    if not case.get("npc_safety") or case["npc_safety"]["mode"] != "avoid_background_collisions":
        raise ValueError("分支执行必须启用背景车避碰")
    actor_ids = {a["id"] for a in case["actors"]}
    validate_proposal(c["proposal"], actor_ids, c["duration_s"])
    if set(c["reference_state"]["vehicles"]) != actor_ids | {"ego"}:
        raise ValueError("分叉参考状态角色不完整")
    if c["tolerances"] != {"position_m": 1.5, "speed_mps": 0.5, "yaw_deg": 10.0, "time_s": 1.0}:
        raise ValueError("首版分叉容差固定，禁止候选放宽")
