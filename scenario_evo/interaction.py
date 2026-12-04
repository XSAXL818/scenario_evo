"""Typed multi-vehicle roles and state-dependent event scheduling (no CARLA import)."""
import math
import re
import copy

from .suite_domain import canonical_hash


def interaction_hash(case):
    return canonical_hash({k: v for k, v in case.items() if k != "content_hash"})


def straight_target_pose(route, location, offset, lookahead=6):
    """Target a compiled straight path without traversing junction branches."""
    origin = route[0]
    yaw = math.radians(origin["yaw"])
    fx, fy = math.cos(yaw), math.sin(yaw)
    index = round((location.x - origin["x"]) * fx + (location.y - origin["y"]) * fy + lookahead)
    pose = copy.deepcopy(route[max(0, min(len(route) - 1, index))])
    pose["x"] -= offset * fy
    pose["y"] += offset * fx
    return pose


NPC_SAFETY = {"mode": "avoid_background_collisions", "min_gap_m": 3.0,
              "reaction_time_s": 0.6, "assumed_deceleration_mps2": 4.0}


def background_speed_limit(actor_id, states, extents, cruise_speed, safety):
    """Straight-path stopping envelope against background cars only; ego is excluded.

    The guard is deliberately conservative during merging. It constrains speed,
    never changes ego control or starts a blocked event. It cannot guarantee safety.
    """
    if safety["mode"] == "off":
        return cruise_speed, None
    own = states[actor_id]
    limit, blocker = cruise_speed, None
    for other_id, other in states.items():
        if other_id == actor_id:
            continue
        ds = other["longitudinal_m"] - own["longitudinal_m"]
        # A merging actor must reserve braking room in its target lane even while
        # still in the adjacent lane. Otherwise it can start an unavoidable merge.
        same_corridor = abs(other["route_lateral_m"] - own["route_lateral_m"]) < (
            extents[actor_id][1] + extents[other_id][1] + 0.4)
        target_corridor = own.get("merging", False) and abs(other["route_lateral_m"]) < extents[other_id][1] + 0.4
        if ds <= 0 or not (same_corridor or target_corridor):
            continue
        gap = ds - extents[actor_id][0] - extents[other_id][0]
        a, reaction = safety["assumed_deceleration_mps2"], safety["reaction_time_s"]
        room = max(0.0, gap - safety["min_gap_m"])
        # Treat the forward vehicle as stopped; front vehicle motion is no guarantee.
        candidate = max(0.0, -a * reaction + math.sqrt((a * reaction) ** 2 + 2 * a * room))
        if candidate < limit:
            limit, blocker = candidate, {"actor": other_id, "bumper_gap_m": gap}
    return limit, blocker


def event_diagnostics(events, started, completed, rows, horizon):
    """Observed gating facts, not a predicted failure cause or a reachability proof."""
    diagnostics = []
    for event in events:
        eid, trigger, aid = event["id"], event["trigger"], event["actor"]
        dependency = trigger["after"]
        since = started.get(dependency) if dependency else 0.0
        eligible = [row for row in rows if since is not None and row["time_s"] >= since + trigger["delay_s"] - 1e-9]
        facts = {
            "dependency_started": dependency is None or dependency in started,
            "delay_satisfied": bool(eligible),
            "progress_seen": any(row["progress_m"] >= trigger["min_ego_progress_m"] for row in eligible),
            "brake_seen": any(row.get("ego_previous_brake", 0) >= trigger["min_ego_brake"] for row in eligible),
            "forward_gap_seen": any(
                0 < ((row["actors"][trigger["reference_actor"]]["longitudinal_m"]
                      - row["actors"][aid]["longitudinal_m"])
                     if trigger.get("reference_actor") in row["actors"]
                     else row["actors"][aid]["longitudinal_m"]) <= trigger["max_gap_m"]
                for row in eligible),
        }
        reasons = [key for key, value in facts.items() if not value]
        if eid not in started and not reasons:
            reasons.append("conditions_not_simultaneous")
        if eid in started and eid not in completed:
            reasons = ["action_not_completed_within_observation"]
        diagnostics.append({"event_id": eid, "status": "completed" if eid in completed else (
            "started" if eid in started else "not_triggered"), "gating_observations": facts,
            "unmet_conditions": reasons, "remaining_budget_at_start_s": None if eid not in started else round(horizon - started[eid], 3),
            "observed_until_s": rows[-1]["time_s"] if rows else 0})
    return diagnostics


def recipe_preflight(recipe, horizon=16.0):
    """Explicit constant-speed screening assumption, advisory only (ego is closed loop)."""
    if recipe["family"] != "brake_then_merge":
        return {"scope": "not_applicable", "warnings": []}
    p = recipe["parameters"]
    assumed_ego_speed = 7.3
    closing = assumed_ego_speed - p["lead_speed"]
    needed = max(0.0, p["lead_distance"] - p["trigger_distance"])
    eta = needed / closing if closing > 0 else (0.0 if needed == 0 else None)
    warnings = []
    if eta is None:
        warnings.append("lead_gap_not_closing_under_assumed_speed")
    elif eta + p["merge_delay"] + 3 > horizon:
        warnings.append("little_time_for_merge_under_assumed_speed")
    if p["merge_speed"] > p["lead_speed"]:
        warnings.append("merging_vehicle_can_catch_braking_lead_requires_npc_guard")
    return {"scope": "advisory_not_validation", "assumptions": {
        "constant_ego_speed_mps": assumed_ego_speed, "ignores_acceleration_and_ego_response": True,
        "merge_execution_allowance_s": 3.0}, "estimated_lead_trigger_s": eta, "warnings": warnings}


def validate_interaction(case):
    if "npc_safety" in case:
        safety = case["npc_safety"]
        if not isinstance(safety, dict) or set(safety) != set(NPC_SAFETY) or safety["mode"] not in ("off", "avoid_background_collisions"):
            raise ValueError("非法背景车避碰配置")
        for key, bounds in {"min_gap_m": (2, 8), "reaction_time_s": (0.2, 2), "assumed_deceleration_mps2": (2, 6)}.items():
            _number(safety[key], *bounds)
    actors, events = case.get("actors"), case.get("events")
    if not isinstance(actors, list) or not actors or not isinstance(events, list) or not events:
        raise ValueError("v2 必须含非空 actors 和 events")
    ids, event_ids = set(), set()
    for actor in actors:
        if set(actor) != {"id", "role", "blueprint", "spawn", "cruise_speed_mps"}:
            raise ValueError("actor 字段不匹配")
        aid = actor["id"]
        if not isinstance(aid, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", aid) or aid == "ego" or aid in ids:
            raise ValueError("actor id 重复或无效")
        ids.add(aid)
        if actor["blueprint"] != "vehicle.tesla.model3":
            raise ValueError("首版仅验证了 model3 车辆")
        _number(actor["cruise_speed_mps"], 0, 14)
        if not isinstance(actor["role"], str) or not actor["role"]:
            raise ValueError("缺少车辆角色")
        pose = actor["spawn"]
        if not isinstance(pose, dict) or not {"x", "y", "z", "yaw"} <= set(pose):
            raise ValueError("spawn 缺少坐标或朝向")
        for value in pose.values():
            _number(value, -1e7, 1e7)
    poses = [case["ego_spawn"], *(a["spawn"] for a in actors)]
    for i, pose in enumerate(poses):
        for other in poses[i + 1:]:
            if math.hypot(pose["x"] - other["x"], pose["y"] - other["y"]) < 7:
                raise ValueError("所有车辆初始中心间距须 >=7m")
    controlled = set()
    for event in events:
        if set(event) != {"id", "actor", "action", "trigger"}:
            raise ValueError("event 字段不匹配")
        eid = event["id"]
        if not isinstance(eid, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", eid) or eid in event_ids:
            raise ValueError("event id 重复或无效")
        if event["actor"] not in ids or event["actor"] in controlled:
            raise ValueError("事件须引用背景车；首版每车仅允许一个持续动作")
        controlled.add(event["actor"])
        action = event["action"]
        if action.get("type") == "brake" and set(action) == {"type", "value"}:
            _number(action["value"], 0.1, 1)
        elif action == {"type": "merge", "target": "ego_route"}:
            pass
        elif action.get("type") == "evade" and set(action) == {"type", "target", "offset_m"} and action["target"] == "adjacent_lane":
            _number(abs(action["offset_m"]), 2.5, 5.0)
        else:
            raise ValueError("不支持的动作或越权控制")
        trigger = event["trigger"]
        allowed_trigger = {"after", "delay_s", "min_ego_progress_m", "min_ego_brake", "max_gap_m"}
        if not set(trigger) <= allowed_trigger | {"reference_actor"} or not allowed_trigger <= set(trigger):
            raise ValueError("trigger 字段不匹配")
        if trigger["after"] is not None and trigger["after"] not in event_ids:
            raise ValueError("after 须引用列表中在先的事件；禁止循环/未知依赖")
        if "reference_actor" in trigger and (
                trigger["reference_actor"] not in ids or trigger["reference_actor"] == event["actor"]):
            raise ValueError("reference_actor 须引用另一辆背景车")
        _number(trigger["delay_s"], 0, case["horizon"])
        _number(trigger["min_ego_progress_m"], 0, 100)
        _number(trigger["min_ego_brake"], 0, 1)
        _number(trigger["max_gap_m"], 1, 120)
        event_ids.add(eid)
    if case.get("content_hash") != interaction_hash(case):
        raise ValueError("v2 场景内容指纹不一致")


def _number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("非法数值或超出执行范围")


class EventScheduler:
    """Evaluate one immutable pre-control snapshot; dependencies never cascade in a tick.

    `after` means the predecessor action started, not that it completed.
    No timeout fallback bypasses ego-state or interaction conditions.
    """
    def __init__(self, events):
        self.events = events
        self.started = {}

    def advance(self, time_s, progress, ego_brake, states):
        previous = dict(self.started)
        started = []
        for event in self.events:
            if event["id"] in previous:
                continue
            trigger = event["trigger"]
            dependency = trigger["after"]
            if dependency is not None and dependency not in previous:
                continue
            since = previous[dependency] if dependency else 0.0
            state = states[event["actor"]]
            ref_actor = trigger.get("reference_actor")
            if ref_actor and ref_actor in states:
                ref_state = states[ref_actor]
                gap_m = ref_state["longitudinal_m"] - state["longitudinal_m"]
            else:
                gap_m = state["longitudinal_m"]
            if (time_s - since + 1e-9 >= trigger["delay_s"]
                    and progress >= trigger["min_ego_progress_m"]
                    and ego_brake >= trigger["min_ego_brake"]
                    and 0 < gap_m <= trigger["max_gap_m"]):
                started.append(event)
        for event in started:
            self.started[event["id"]] = time_s
        return started


def add_queue_occupy_interaction(case, head_pose, tail_pose, side_pose):
    """A stopped queue in the ego lane plus a car in the adjacent lane ahead of it.

    Three actors, one of which starts in another lane, so the online phase can both release
    the queue (longitudinal order) and merge the side car in (lateral timing).
    """
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "head", "role": "queue_head_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": head_pose, "cruise_speed_mps": p["head_speed"]},
        {"id": "tail", "role": "queue_tail_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": tail_pose, "cruise_speed_mps": p["tail_speed"]},
        {"id": "side", "role": "adjacent_lane_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": side_pose, "cruise_speed_mps": p["side_speed"]},
    ]
    case["events"] = [
        {"id": "head_brakes", "actor": "head", "action": {"type": "brake", "value": p["head_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["head_trigger"]}},
        {"id": "tail_brakes", "actor": "tail", "action": {"type": "brake", "value": p["tail_brake"]},
         "trigger": {"after": "head_brakes", "delay_s": p["queue_delay"], "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["tail_trigger"]}},
        {"id": "side_brakes", "actor": "side", "action": {"type": "brake", "value": p["side_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["side_trigger"]}},
    ]
    case["interaction_intent"] = ("自车车道被两车队列占道、相邻车道另有一车在前；在线阶段决定队列释放顺序、"
                                  "各车目标速度，以及是否/何时把侧车并入自车车道")
    case["content_hash"] = interaction_hash(case)
    return case


def add_cutin_online_interaction(case, lead_pose, side_pose):
    """Head car stopped in the ego lane, side car stopped in the adjacent lane.

    Neither car changes lane in the prefix, so the lateral decision is left entirely to the
    online phase: it may release the head car, merge the side car in (at a chosen speed), or
    hold both. That is the family that exercises the `merge` action.
    """
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "lead", "role": "queue_head_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": lead_pose, "cruise_speed_mps": p["lead_speed"]},
        {"id": "side", "role": "adjacent_lane_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": side_pose, "cruise_speed_mps": p["side_speed"]},
    ]
    case["events"] = [
        {"id": "lead_brakes", "actor": "lead", "action": {"type": "brake", "value": p["lead_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["lead_trigger"]}},
        {"id": "side_brakes", "actor": "side", "action": {"type": "brake", "value": p["side_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     # No ego-brake condition: the side car must stop while the ego is still far
                     # away, otherwise this event only completes once the ego nears the head car
                     # (measured takeover slipped to t=10 s and the ego had already passed it).
                     "min_ego_brake": 0, "max_gap_m": p["side_trigger"]}},
    ]
    case["interaction_intent"] = ("同车道前车停稳、相邻车道侧车也停稳；在线阶段决定何时以何速度让侧车并入，"
                                  "或先释放前车")
    case["content_hash"] = interaction_hash(case)
    return case


def add_platoon_interaction(case, poses):
    """Three same-lane cars that brake in a cascade; only the release order is free.

    poses maps actor id (head/middle/tail) to a spawn pose. Every actor owns exactly one
    prefix event, which the periodic interface requires.
    """
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "head", "role": "platoon_head_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": poses["head"], "cruise_speed_mps": p["head_speed"]},
        {"id": "middle", "role": "platoon_middle_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": poses["middle"], "cruise_speed_mps": p["middle_speed"]},
        {"id": "tail", "role": "platoon_tail_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": poses["tail"], "cruise_speed_mps": p["tail_speed"]},
    ]
    case["events"] = [
        {"id": "head_brakes", "actor": "head", "action": {"type": "brake", "value": p["head_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["head_trigger"]}},
        {"id": "middle_brakes", "actor": "middle", "action": {"type": "brake", "value": p["middle_brake"]},
         "trigger": {"after": "head_brakes", "delay_s": p["cascade_delay"], "min_ego_progress_m": 5,
                     "min_ego_brake": p["ego_brake_threshold"], "max_gap_m": p["middle_trigger"]}},
        {"id": "tail_brakes", "actor": "tail", "action": {"type": "brake", "value": p["tail_brake"]},
         "trigger": {"after": "middle_brakes", "delay_s": p["cascade_delay"], "min_ego_progress_m": 5,
                     "min_ego_brake": p["ego_brake_threshold"], "max_gap_m": p["tail_trigger"]}},
    ]
    case["interaction_intent"] = "同车道三车依次制动停稳，在线阶段决定分批释放顺序与各车目标速度"
    case["content_hash"] = interaction_hash(case)
    return case


def add_queue_chain_interaction(case, lead_pose, queue_pose):
    """Same-lane queue: both background cars brake to a stop in the ego's lane.

    Unlike brake_then_merge there is no lane change in the prefix, so the online phase can
    only choose a release order and target speeds. That is the mechanism a fixed heuristic
    cannot express.
    """
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "lead", "role": "queue_head_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": lead_pose, "cruise_speed_mps": p["lead_speed"]},
        {"id": "queue", "role": "queue_tail_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": queue_pose, "cruise_speed_mps": p["queue_speed"]},
    ]
    case["events"] = [
        {"id": "lead_brakes", "actor": "lead", "action": {"type": "brake", "value": p["lead_brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["lead_trigger_distance"]}},
        {"id": "queue_brakes", "actor": "queue", "action": {"type": "brake", "value": p["queue_brake"]},
         "trigger": {"after": "lead_brakes", "delay_s": p["queue_delay"], "min_ego_progress_m": 5,
                     "min_ego_brake": p["ego_brake_threshold"], "max_gap_m": p["queue_trigger_distance"]}},
    ]
    case["interaction_intent"] = "同车道前车先制动停稳，队列尾车随即停在其后方，在线阶段决定释放顺序与目标速度"
    case["content_hash"] = interaction_hash(case)
    return case


def add_brake_merge_interaction(case, lead, merging):
    """Convert two compiled legacy geometries to one exact-spawn v2 case."""
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "lead", "role": "lead_braking_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": lead["npc_spawn"], "cruise_speed_mps": p["lead_speed"]},
        {"id": "merging", "role": "adjacent_merging_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": merging["npc_spawn"], "cruise_speed_mps": p["merge_speed"]},
    ]
    case["events"] = [
        {"id": "lead_brakes", "actor": "lead", "action": {"type": "brake", "value": p["brake"]},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["trigger_distance"]}},
        {"id": "merge_on_response", "actor": "merging", "action": {"type": "merge", "target": "ego_route"},
         "trigger": {"after": "lead_brakes", "delay_s": p["merge_delay"], "min_ego_progress_m": 5,
                     "min_ego_brake": p["ego_brake_threshold"], "max_gap_m": p["merge_trigger_distance"]}},
    ]
    case["interaction_intent"] = "前车制动后，侧车在自车出现制动响应且位于前向邻近区间时切入"
    case["content_hash"] = interaction_hash(case)
    return case


def add_cutout_reveal_interaction(case, obstacle_pose, occluder_pose, evade_offset_m):
    """Lead occluder cruises in the ego lane toward a stopped obstacle, then swerves out.

    This models the classic 'cut-out reveal' (鬼探头/前车闪避暴露静止障碍) mechanism:
    `obstacle` holds stationary in the ego lane from the start, while `occluder` travels ahead
    of the ego and suddenly evades to `evade_offset_m` in the adjacent lane, revealing the
    stationary obstacle at short range.
    """
    p = case["recipe"]["parameters"]
    case["schema"] = "carla-test-case-v2"
    case["actors"] = [
        {"id": "obstacle", "role": "stationary_obstacle_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": obstacle_pose, "cruise_speed_mps": 0.0},
        {"id": "occluder", "role": "occluding_lead_vehicle", "blueprint": case["npc_blueprint"],
         "spawn": occluder_pose, "cruise_speed_mps": p["occluder_speed"]},
    ]
    case["events"] = [
        {"id": "obstacle_holds", "actor": "obstacle", "action": {"type": "brake", "value": 1.0},
         "trigger": {"after": None, "delay_s": 0, "min_ego_progress_m": 0,
                     "min_ego_brake": 0, "max_gap_m": 120}},
        {"id": "occluder_evades", "actor": "occluder",
         "action": {"type": "evade", "target": "adjacent_lane", "offset_m": round(float(evade_offset_m), 3)},
         "trigger": {"after": "obstacle_holds", "delay_s": 0, "min_ego_progress_m": 5,
                     "min_ego_brake": 0, "max_gap_m": p["evade_trigger_gap"],
                     "reference_actor": "obstacle"}},
    ]
    case["interaction_intent"] = "同车道遮挡前车巡航接近前方静止障碍车，随后突然横向闪避至相邻车道，将静止障碍车暴露给后方自车"
    case["content_hash"] = interaction_hash(case)
    return case
