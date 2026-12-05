from dataclasses import dataclass, asdict
import hashlib
import json
import math

FAMILIES = {
    "lead_brake": {"distance": (8, 40), "trigger_distance": (6, 40), "npc_speed": (2, 16), "brake": (0.4, 1)},
    "stopped_vehicle": {"distance": (30, 70)},
    "cut_in": {"distance": (16, 50), "trigger_distance": (2, 30), "npc_speed": (4, 14)},
    # Pedestrian crossing: a lateral intrusion by a non-vehicle actor. Kept as a first-class
    # family because the objective covers hazards beyond cars changing lanes.
    "pedestrian_cross": {"distance": (20, 60), "trigger_distance": (10, 35), "walk_speed": (1.0, 2.0)},
}

MULTI_FAMILIES = {
    "brake_then_merge": {
        "lead_distance": (34, 50), "merge_distance": (16, 26),
        "trigger_distance": (18, 32), "lead_speed": (5, 9),
        "merge_speed": (6, 10), "brake": (0.4, 1.0),
        "merge_delay": (0.2, 1.2), "ego_brake_threshold": (0.05, 0.3),
        "merge_trigger_distance": (4, 32),
    },
    # Same-lane queue: two stopped background cars in front of the ego, so the generator has
    # to choose a release order instead of a single lane-change moment. The head car brakes
    # almost immediately (its own gap is large), the tail car brakes once the ego closes in.
    "queue_chain": {
        "lead_distance": (42, 52), "queue_distance": (18, 30),
        "lead_trigger_distance": (46, 60), "queue_trigger_distance": (12, 26),
        "lead_speed": (4, 8), "queue_speed": (3, 7),
        "lead_brake": (0.4, 0.9), "queue_brake": (0.3, 0.8),
        "queue_delay": (0.2, 1.0), "ego_brake_threshold": (0.05, 0.3),
    },
    # Three cars in the ego's lane that brake in a cascade and must be released in some order.
    # A single fixed heuristic has to pick one speed for all three, so the release order is
    # exactly the coordination a per-actor online decision can express and a rule cannot.
    "platoon_release": {
        "head_distance": (46, 58), "middle_distance": (30, 40), "tail_distance": (18, 26),
        # Every trigger band must cover its own spawn distance: the ego stops behind the tail
        # car, so a head-car gap threshold below head_distance would never be reached.
        "head_trigger": (60, 74), "middle_trigger": (42, 56), "tail_trigger": (28, 42),
        "head_speed": (4, 8), "middle_speed": (4, 8), "tail_speed": (4, 8),
        "head_brake": (0.4, 0.9), "middle_brake": (0.4, 0.9), "tail_brake": (0.4, 0.9),
        "cascade_delay": (0.2, 1.0), "ego_brake_threshold": (0.05, 0.3),
    },
    # A stopped head car in the ego's lane plus a stopped car in the adjacent lane. The online
    # phase must choose when (and how fast) to let the side car merge in, so this is the family
    # that actually exercises the lateral `merge` action.
    "cutin_online": {
        # The ego cruises at ~7 m/s and overtakes a stopped side car in ~2 s, so the side car
        # must sit far ahead of the ego's stopping point for a merge to be possible at all.
        # The head car is a distant blocker (it only exists to give the ego lane a reason to be
        # occupied and to give every actor a prefix event).
        # The trigger band must cover the spawn distance so the head car brakes as soon as the
        # ego has progressed 5 m; otherwise its event completes late and the events_complete
        # takeover slides past the point where the ego overtakes the side car.
        "lead_distance": (85, 95), "lead_trigger": (96, 108),
        "side_distance": (50, 60), "side_trigger": (61, 72),
        "lead_speed": (4, 8), "side_speed": (4, 8),
        "lead_brake": (0.4, 0.9), "side_brake": (0.6, 1.0),
        "ego_brake_threshold": (0.05, 0.3),
    },
    # A3: a stopped queue blocks the ego's lane while a third car occupies the adjacent lane
    # ahead of the queue. The ego policy follows a fixed route and cannot detour on its own, so
    # the measurable pressure is longitudinal (queue release order) combined with a lateral
    # threat the generator can create at will by merging the side car in.
    "queue_occupy": {
        "head_distance": (30, 40), "tail_distance": (15, 22), "side_distance": (42, 54),
        "head_trigger": (42, 54), "tail_trigger": (28, 40), "side_trigger": (56, 68),
        "head_speed": (4, 8), "tail_speed": (4, 8), "side_speed": (4, 8),
        "head_brake": (0.4, 0.9), "tail_brake": (0.4, 0.9), "side_brake": (0.6, 1.0),
        "queue_delay": (0.2, 1.0), "ego_brake_threshold": (0.05, 0.3),
    },
    # Cut-out reveal ("鬼探头/遮挡闪避"): a cruising lead vehicle in the ego's lane blocks line of
    # sight to a stopped vehicle ahead, then abruptly swerves into the adjacent lane when it gets
    # close to the obstacle, suddenly exposing the stationary hazard to the following ego.
    "cutout_reveal": {
        "obstacle_distance": (34, 52), "occluder_distance": (8, 24),
        "evade_trigger_gap": (12, 40), "occluder_speed": (5, 9),
    },
}
ALL_FAMILIES = {**FAMILIES, **MULTI_FAMILIES}


def canonical_hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def validate_recipe(recipe):
    if not isinstance(recipe, dict) or set(recipe) != {"family", "parameters"}:
        raise ValueError("recipe 须仅包含 family 和 parameters")
    family = recipe["family"]
    if family not in ALL_FAMILIES:
        raise ValueError("未知场景族")
    bounds = ALL_FAMILIES[family]
    if not isinstance(recipe["parameters"], dict) or set(recipe["parameters"]) != set(bounds):
        raise ValueError(f"{family} 参数字段不完整或包含越权字段")
    for key, value in recipe["parameters"].items():
        low, high = bounds[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"场景参数 {key} 越界")
    if family == "brake_then_merge" and recipe["parameters"]["lead_distance"] - recipe["parameters"]["merge_distance"] < 10:
        raise ValueError("前车与切入车纵向初始距离至少相差 10m")
    if family == "queue_chain":
        p = recipe["parameters"]
        if p["queue_distance"] < 12:
            raise ValueError("队列尾车距自车至少 12m")
        if p["lead_distance"] - p["queue_distance"] < 12 - 1e-9:
            raise ValueError("队列两车纵向初始距离至少相差 12m")
    if family == "platoon_release":
        p = recipe["parameters"]
        if p["tail_distance"] < 16:
            raise ValueError("车队尾车距自车至少 16m")
        if p["middle_distance"] - p["tail_distance"] < 10 - 1e-9:
            raise ValueError("车队中车与尾车至少相差 10m")
        if p["head_distance"] - p["middle_distance"] < 10 - 1e-9:
            raise ValueError("车队头车与中车至少相差 10m")
    if family == "cutin_online":
        p = recipe["parameters"]
        if p["side_distance"] < 40:
            raise ValueError("侧车须在自车前方至少 40m：自车 ~7m/s 会在 2s 内超过近处的静止侧车")
        if p["lead_distance"] - p["side_distance"] < 20:
            raise ValueError("头车与侧车至少相差 20m，否则侧车并入空间不足")
    if family == "queue_occupy":
        p = recipe["parameters"]
        if p["tail_distance"] < 12:
            raise ValueError("队列尾车距自车至少 12m")
        if p["head_distance"] - p["tail_distance"] < 10 - 1e-9:
            raise ValueError("队列两车至少相差 10m")
        if p["side_distance"] - p["head_distance"] < 8:
            raise ValueError("侧车须在队列头车前方至少 8m，否则并入无空间")
    if family == "cutout_reveal":
        p = recipe["parameters"]
        if p["obstacle_distance"] - p["occluder_distance"] < 14 - 1e-9:
            raise ValueError("静止障碍车与遮挡前车初始距离至少相差 14m")
    return recipe


EGO_BEHAVIORS = ("normal", "cautious", "aggressive")  # CARLA BehaviorAgent presets
EGO_PERCEPTIONS = ("ground_truth", "los_occluded")    # Omniscient ground-truth vs Line-of-Sight ray-occlusion


def validate_case(case):
    validate_recipe(case["recipe"])
    if case.get("schema") not in ("carla-test-case-v1", "carla-test-case-v2"):
        raise ValueError("不支持的场景 schema")
    from .sut import SUT_NAMES
    if case["policy"]["name"] not in SUT_NAMES:
        raise ValueError(f"自车策略必须是 {sorted(SUT_NAMES)} 之一，"
                         f"收到 {case['policy']['name']!r}")
    # The ego behaviour is an explicit experimental factor. It used to be pinned to "normal",
    # which made "does the effect depend on the ego policy?" untestable by construction.
    if case["policy"].get("behavior", "normal") not in EGO_BEHAVIORS:
        raise ValueError(f"自车行为必须是 {sorted(EGO_BEHAVIORS)} 之一，"
                         f"收到 {case['policy'].get('behavior')!r}")
    perception = case["policy"].get("perception", "ground_truth")
    if perception not in EGO_PERCEPTIONS:
        raise ValueError(f"自车感知模式必须是 {sorted(EGO_PERCEPTIONS)} 之一，"
                         f"收到 {perception!r}")
    speeds = case.get("initial_speed") or {}
    if not isinstance(speeds, dict):
        raise ValueError("initial_speed 必须是 角色 -> m/s 的映射")
    for role, value in speeds.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f"initial_speed[{role}] 必须是数值")
        if not 0.0 <= float(value) <= 30.0:
            raise ValueError(f"initial_speed[{role}] 必须在 [0, 30] m/s")
    if case["dt"] != 0.05 or not 8 <= case["horizon"] <= 20:
        raise ValueError("仿真步长/时长无效")
    if len(case["route"]) < 80:
        raise ValueError("主车路线过短")
    if case["schema"] == "carla-test-case-v2":
        from .interaction import validate_interaction
        validate_interaction(case)
        if "continuation" in case:
            from .branching import validate_continuation
            validate_continuation(case)
        if "periodic" in case:
            from .periodic import validate_periodic
            validate_periodic(case)
    elif case["recipe"]["family"] not in FAMILIES:
        raise ValueError("多车场景必须使用 v2 schema")
    return case


def deterministic_recipes(count, seed, families=None):
    import random
    rng = random.Random(seed)
    families = list(FAMILIES if families is None else families)
    if not families or any(f not in ALL_FAMILIES for f in families):
        raise ValueError("需要至少一个已支持场景族")
    result = []
    for index in range(count):
        family = families[index % len(families)]
        params = {key: round(rng.uniform(low, high), 3) for key, (low, high) in ALL_FAMILIES[family].items()}
        if family == "brake_then_merge":
            params["lead_distance"] = max(params["lead_distance"], params["merge_distance"] + 10)
        elif family == "queue_chain":
            params["queue_distance"] = max(params["queue_distance"], 12)
            params["lead_distance"] = max(params["lead_distance"], params["queue_distance"] + 12)
        elif family == "platoon_release":
            params["tail_distance"] = max(params["tail_distance"], 16)
            params["middle_distance"] = max(params["middle_distance"], params["tail_distance"] + 10)
            params["head_distance"] = max(params["head_distance"], params["middle_distance"] + 10)
        elif family == "queue_occupy":
            params["tail_distance"] = max(params["tail_distance"], 12)
            params["head_distance"] = max(params["head_distance"], params["tail_distance"] + 10)
            params["side_distance"] = max(params["side_distance"], params["head_distance"] + 8)
        elif family == "cutout_reveal":
            params["obstacle_distance"] = max(params["obstacle_distance"], params["occluder_distance"] + 14)
        result.append({"family": family, "parameters": params})
    return result
