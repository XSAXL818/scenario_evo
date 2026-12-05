"""固定 BehaviorAgent + 单车/多车交互；独占空世界，不移动用户演员。"""
import copy
import hashlib
import math
import queue
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from .carla_backend import connect
from .config import ROOT
from .suite_domain import canonical_hash, validate_case, validate_recipe
from .interaction import (EventScheduler, add_brake_merge_interaction, straight_target_pose,
                          NPC_SAFETY, background_speed_limit, event_diagnostics, recipe_preflight, interaction_hash)
from .branching import StopGate, ActionLifecycle, compare_states


# 遮挡车闪避（evade）的横向过渡时长。余弦 S 型斜坡在两端的速度与加速度都为 0，
# 峰值横向加速度为 pi^2 * dy / (2 * T^2)：dy=3.5 m、T=2.8 s 时约 2.20 m/s²，
# 为 CARLA 悬架与 PID 超调留出约 30% 余量，确保落在 3.0 m/s² 包络内。
# cut_in 族的有效搜索上界（秒）。
# 该族沿用 v1 遗留的速度单位语义：recipe 里的 npc_speed 被**直接**送进以 km/h 为单位的
# PID 控制器，因此 npc_speed = 12.6 的实际含义是 12.6 km/h = 3.5 m/s，
# 而主车巡航约 7.2 m/s。NPC 只有主车一半速度，触发偏晚时主车已甩开 20+ m，
# 事件无法完成（实测 trigger_at_s >= 6.0 时 valid=False）。故有效区间收口到 5.0 s。
CUT_IN_VALID_TRIGGER_MAX_S = 5.0

EVADE_RAMP_DURATION_S = 2.8
# 闪避转向限幅：抑制 PID 在斜坡起点/终点的瞬态尖峰。
EVADE_STEER_LIMIT = 0.35


def serialize_transform(t):
    return {"x": t.location.x, "y": t.location.y, "z": t.location.z,
            "yaw": t.rotation.yaw, "pitch": t.rotation.pitch, "roll": t.rotation.roll}


def transform(data):
    import carla
    return carla.Transform(carla.Location(x=data["x"], y=data["y"], z=data["z"]),
                           carla.Rotation(yaw=data["yaw"], pitch=data.get("pitch", 0), roll=data.get("roll", 0)))


def policy_spec(behavior="normal", perception="ground_truth"):
    """Describe the ego policy that actually ran.

    `behavior` used to be hardcoded to "normal" here, so a run with any other behaviour would have
    recorded a policy that never ran. Provenance has to follow the argument, not the default.
    When `perception="los_occluded"`, the spec records the Line-of-Sight ray-occlusion observation
    mode while keeping full backward compatibility when `perception="ground_truth"`.
    """
    folder = ROOT / "vendor/carla_python/agents"
    digest = hashlib.sha256()
    for p in sorted(folder.rglob("*.py")):
        digest.update(str(p.relative_to(folder)).encode())
        digest.update(p.read_bytes())
    if perception == "los_occluded":
        digest.update(b"::los_occluded_perception_v1")
        return {
            "name": "BehaviorAgent",
            "behavior": behavior,
            "perception": "los_occluded",
            "source_sha256": digest.hexdigest(),
            "configuration": f"official_defaults_{behavior}_los_occluded",
            "observation": "Line-of-Sight ray-occlusion filtered actor states",
        }
    return {"name": "BehaviorAgent", "behavior": behavior,
            "source_sha256": digest.hexdigest(),
            "configuration": f"official_defaults_{behavior}",
            "observation": "CARLA ground-truth actor states"}


def filter_occluded_vehicles(ego_loc, ego_forward, vehicles):
    """2D geometric Line-of-Sight occlusion filter from the ego's sensor origin.

    Given `ego_loc` (with `.x`, `.y`), unit forward vector `ego_forward` (`(fx, fy)`), and a list
    of candidate `vehicles`, removes any target vehicle `T` whose line of sight from `ego_loc` is
    blocked by a closer vehicle `B` (`0 < s_B < s_T - 2.0`), where `B`'s lateral distance to the
    sight ray `ego_loc -> T` is within `B`'s effective half-width (`max(extent.y, 0.95) + 0.35`).
    """
    fx, fy = float(ego_forward[0]), float(ego_forward[1])
    items = []
    for v in vehicles:
        loc = v.get_location()
        dx = float(loc.x) - float(ego_loc.x)
        dy = float(loc.y) - float(ego_loc.y)
        dist = math.hypot(dx, dy)
        s = dx * fx + dy * fy
        ext_y = getattr(getattr(v, "bounding_box", None), "extent", None)
        half_w = max(float(getattr(ext_y, "y", 0.95)), 0.95) + 0.35
        items.append((v, dx, dy, dist, s, half_w))

    visible = []
    for target, t_dx, t_dy, t_dist, t_s, _ in items:
        if t_dist < 1e-3 or t_s <= 0:
            visible.append(target)
            continue
        ray_x, ray_y = t_dx / t_dist, t_dy / t_dist
        occluded = False
        for blocker, b_dx, b_dy, b_dist, b_s, b_half_w in items:
            if blocker.id == target.id:
                continue
            if b_s <= 0.5 or b_dist >= t_dist - 2.0:
                continue
            proj = b_dx * ray_x + b_dy * ray_y
            if proj <= 0 or proj >= t_dist:
                continue
            perp = abs(-b_dx * ray_y + b_dy * ray_x)
            if perp <= b_half_w:
                occluded = True
                break
        if not occluded:
            visible.append(target)
    return visible



CLEANUP_FAILURES = []


def run_teardown(client, world, sensors, actors, weather, lights, previous, changed):
    """Restore the world without ever raising.

    A wedged or slow server must not destroy an otherwise complete run: the result is already
    computed when teardown starts. Every step is guarded and its failure is recorded, so the next
    cell can tell whether residue was left behind instead of the whole run being reported failed.
    """
    failures = []

    def step(name, action):
        try:
            action()
        except Exception as error:  # noqa: BLE001 - teardown must never propagate
            failures.append({"step": name, "error": f"{type(error).__name__}: {error}"})

    for index, sensor in enumerate(sensors):
        step(f"sensor[{index}].stop", sensor.stop)
        step(f"sensor[{index}].destroy", sensor.destroy)
    def destroy_actors():
        # carla is imported lazily elsewhere in this module; keep the import inside the guarded
        # step so an import failure is recorded like any other teardown failure.
        import carla as carla_module
        client.apply_batch_sync(
            [carla_module.command.DestroyActor(actor.id) for actor in reversed(list(actors))], False)

    step("destroy_actors", destroy_actors)
    step("restore_weather", lambda: world.set_weather(weather))
    for index, (light, state, frozen) in enumerate(lights):
        step(f"light[{index}].state", lambda light=light, state=state: light.set_state(state))
        step(f"light[{index}].freeze", lambda light=light, frozen=frozen: light.freeze(frozen))
    if changed:
        step("restore_settings", lambda: world.apply_settings(previous))
    return {"schema": "cleanup-v1", "ok": not failures, "failures": failures,
            "note": "清理失败不影响已计算的结果；失败项已记录，供下一格判断世界残留。"}

class SuiteRuntime:
    def __init__(self):
        self.client = connect()
        self.world = self.client.get_world()
        self.map = self.world.get_map()
        self.policy = policy_spec()

    def require_empty(self):
        if self.world.get_settings().synchronous_mode:
            raise RuntimeError("当前世界为同步模式；需要独立且无其他 tick 客户端的世界")
        if self.world.get_actors().filter("vehicle.*") or self.world.get_actors().filter("walker.pedestrian.*"):
            raise RuntimeError("世界已有车辆/行人；不会删除用户演员")

    def discover(self):
        """地图语义只读发现，返回两个相距足够远、可具体重放的直线路线。"""
        self.require_empty()
        candidates = []
        for wp in self.map.generate_waypoints(5):
            if wp.is_junction:
                continue
            current, route = wp, [wp]
            forward = wp.transform.get_forward_vector()
            for _ in range(170):
                options = current.next(1)
                if not options:
                    break
                current = min(options, key=lambda x: abs((x.transform.rotation.yaw - wp.transform.rotation.yaw + 180) % 360 - 180))
                yaw = (current.transform.rotation.yaw - wp.transform.rotation.yaw + 180) % 360 - 180
                d = current.transform.location - wp.transform.location
                if abs(yaw) > 3 or abs(d.x * forward.y - d.y * forward.x) > 0.5:
                    break
                route.append(current)
            if len(route) >= 150:
                start = route[0].transform.location
                if all(start.distance(transform(item[0]).location) > 45 for item in candidates):
                    candidates.append([serialize_transform(w.transform) for w in route])
            if len(candidates) == 2:
                break
        if not candidates:
            raise RuntimeError("当前地图没有 >=150m 的直线路线")
        return candidates

    def compile(self, recipe, route, case_id, seed):
        validate_recipe(recipe)
        if recipe["family"] == "queue_occupy":
            p = recipe["parameters"]
            base = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["head_distance"], 40),
                "trigger_distance": min(max(p["head_trigger"], 12), 35),
                "npc_speed": min(max(p["head_speed"], 5), 11),
                "brake": min(max(p["head_brake"], 0.4), 1)}}, route, case_id, seed)
            head_pose = copy.deepcopy(route[round(p["head_distance"])])
            head_pose["z"] += 0.5
            tail_pose = copy.deepcopy(route[round(p["tail_distance"])])
            tail_pose["z"] += 0.5
            center = self.map.get_waypoint(transform(route[round(p["side_distance"])]).location)
            side_pose = None
            for side in ("right", "left"):
                lane = center.get_right_lane() if side == "right" else center.get_left_lane()
                if lane is None or lane.lane_type.name != "Driving" or lane.lane_id * center.lane_id <= 0:
                    continue
                side_pose = serialize_transform(lane.transform)
                side_pose["z"] += 0.5
                break
            if side_pose is None:
                raise RuntimeError("当前路线没有同向相邻车道，无法构造 queue_occupy")
            case = copy.deepcopy(base)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 18.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            from .interaction import add_queue_occupy_interaction
            case = add_queue_occupy_interaction(case, head_pose, tail_pose, side_pose)
            case["npc_safety"] = copy.deepcopy(NPC_SAFETY)
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        if recipe["family"] == "cutin_online":
            p = recipe["parameters"]
            base = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["lead_distance"], 40),
                "trigger_distance": min(max(p["lead_trigger"], 12), 35),
                "npc_speed": min(max(p["lead_speed"], 5), 11),
                "brake": min(max(p["lead_brake"], 0.4), 1)}}, route, case_id, seed)
            lead_pose = copy.deepcopy(route[round(p["lead_distance"])])
            lead_pose["z"] += 0.5
            # The side car needs to be far ahead (beyond cut_in's 50 m bound), so resolve the
            # adjacent lane directly at the chosen route distance instead of reusing that family.
            center = self.map.get_waypoint(transform(route[round(p["side_distance"])]).location)
            side_pose = None
            for side in ("right", "left"):
                lane = center.get_right_lane() if side == "right" else center.get_left_lane()
                if lane is None or lane.lane_type.name != "Driving" or lane.lane_id * center.lane_id <= 0:
                    continue
                side_pose = serialize_transform(lane.transform)
                side_pose["z"] += 0.5
                break
            if side_pose is None:
                raise RuntimeError("当前路线没有同向相邻车道，无法构造 cutin_online")
            case = copy.deepcopy(base)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 18.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            from .interaction import add_cutin_online_interaction
            case = add_cutin_online_interaction(case, lead_pose, side_pose)
            case["npc_safety"] = copy.deepcopy(NPC_SAFETY)
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        if recipe["family"] == "platoon_release":
            p = recipe["parameters"]
            base = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["head_distance"], 40),
                "trigger_distance": min(max(p["head_trigger"], 12), 35),
                "npc_speed": min(max(p["head_speed"], 5), 11),
                "brake": min(max(p["head_brake"], 0.4), 1)}}, route, case_id, seed)
            poses = {}
            for actor, key in (("head", "head_distance"), ("middle", "middle_distance"),
                               ("tail", "tail_distance")):
                pose = copy.deepcopy(route[round(p[key])])
                pose["z"] += 0.5
                poses[actor] = pose
            case = copy.deepcopy(base)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 18.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            from .interaction import add_platoon_interaction
            case = add_platoon_interaction(case, poses)
            case["npc_safety"] = copy.deepcopy(NPC_SAFETY)
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        if recipe["family"] == "queue_chain":
            p = recipe["parameters"]
            base = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["lead_distance"], 40),
                "trigger_distance": min(max(p["lead_trigger_distance"], 12), 35),
                "npc_speed": min(max(p["lead_speed"], 5), 11),
                "brake": min(max(p["lead_brake"], 0.4), 1)}}, route, case_id, seed)
            lead_pose = copy.deepcopy(route[round(p["lead_distance"])])
            lead_pose["z"] += 0.5
            queue_pose = copy.deepcopy(route[round(p["queue_distance"])])
            queue_pose["z"] += 0.5
            case = copy.deepcopy(base)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 16.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            from .interaction import add_queue_chain_interaction
            case = add_queue_chain_interaction(case, lead_pose, queue_pose)
            case["npc_safety"] = copy.deepcopy(NPC_SAFETY)
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        if recipe["family"] == "brake_then_merge":
            p = recipe["parameters"]
            lead = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["lead_distance"], 40), "trigger_distance": p["trigger_distance"],
                "npc_speed": p["lead_speed"], "brake": p["brake"]}}, route, case_id, seed)
            # Multi-vehicle lead placement has its own bounds; keep the legacy compiler unchanged.
            lead["npc_spawn"] = copy.deepcopy(route[round(p["lead_distance"])])
            lead["npc_spawn"]["z"] += 0.5
            merging = self.compile({"family": "cut_in", "parameters": {
                "distance": p["merge_distance"], "trigger_distance": min(p["merge_trigger_distance"], 30),
                "npc_speed": p["merge_speed"]}}, route, case_id, seed)
            # Check adjacent-lane heading; longer lane feasibility needs live validation.
            merge_pose = merging["npc_spawn"]
            center = self.map.get_waypoint(transform(route[round(p["merge_distance"])]).location)
            neighbor = self.map.get_waypoint(transform(merge_pose).location)
            angle = abs((neighbor.transform.rotation.yaw - center.transform.rotation.yaw + 180) % 360 - 180)
            if angle > 5:
                raise RuntimeError("相邻车道朝向不一致，不能编译多车切入")
            case = copy.deepcopy(lead)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 16.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            case = add_brake_merge_interaction(case, lead, merging)
            case["npc_safety"] = copy.deepcopy(NPC_SAFETY)
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        if recipe["family"] == "cutout_reveal":
            p = recipe["parameters"]
            base = self.compile({"family": "lead_brake", "parameters": {
                "distance": min(p["obstacle_distance"], 40),
                "trigger_distance": 15,
                "npc_speed": p["occluder_speed"],
                "brake": 0.8}}, route, case_id, seed)
            obstacle_pose = copy.deepcopy(route[round(p["obstacle_distance"])])
            obstacle_pose["z"] += 0.5
            occluder_pose = copy.deepcopy(route[round(p["occluder_distance"])])
            occluder_pose["z"] += 0.5
            center = self.map.get_waypoint(transform(route[round(p["occluder_distance"])]).location)
            origin_loc = transform(route[0]).location
            yaw_rad = math.radians(route[0]["yaw"])
            rx_u, ry_u = -math.sin(yaw_rad), math.cos(yaw_rad)
            evade_offset = None
            for side in ("right", "left"):
                lane = center.get_right_lane() if side == "right" else center.get_left_lane()
                if lane is None or lane.lane_type.name != "Driving" or lane.lane_id * center.lane_id <= 0:
                    continue
                loc = lane.transform.location
                evade_offset = (loc.x - origin_loc.x) * rx_u + (loc.y - origin_loc.y) * ry_u
                if abs(evade_offset) >= 2.5:
                    break
            if evade_offset is None or abs(evade_offset) < 2.5:
                raise RuntimeError("当前路线没有同向相邻车道，无法构造 cutout_reveal")
            case = copy.deepcopy(base)
            case["recipe"] = copy.deepcopy(recipe)
            case["horizon"] = 16.0
            for key in ("npc_spawn", "event_rule", "npc_spawn_candidates", "npc_merge_direction"):
                case.pop(key, None)
            from .interaction import add_cutout_reveal_interaction
            case = add_cutout_reveal_interaction(case, obstacle_pose, occluder_pose, evade_offset)
            # NPC safety is disabled so the occluder does not prematurely brake 25 m behind the
            # obstacle before its evasion trigger fires.
            case["npc_safety"] = {**NPC_SAFETY, "mode": "off"}
            case["content_hash"] = interaction_hash(case)
            return validate_case(case)
        is_ped = recipe["family"] == "pedestrian_cross"
        # cut_in 在 trigger_at_s 偏大时需要足够的触发后时间完成换道：
        # 旧值 12 s 在 t=9 s 触发时只剩 3 s，换道未完成即截断。
        validate_case_data = {"schema": "carla-test-case-v1", "id": case_id, "seed": seed,
            "map": self.map.name, "policy": self.policy, "dt": 0.05, "horizon": 15.0,
            "recipe": recipe, "ego_spawn": copy.deepcopy(route[0]), "route": copy.deepcopy(route),
            "traffic_lights": "fixed_green_for_isolated_interaction",
            "weather": {"cloudiness": 0.0, "precipitation": 0.0, "sun_altitude_angle": 70.0,
                        "fog_density": 0.0, "wetness": 0.0},
            "ego_blueprint": "vehicle.tesla.model3",
            "npc_blueprint": "walker.pedestrian.0018" if is_ped else "vehicle.tesla.model3"}
        validate_case_data["event_rule"] = {
            "lead_brake": "distance_threshold_or_4_seconds; requires ego_progress>5m",
            "stopped_vehicle": "initial_stationary_obstacle",
            "cut_in": "distance_threshold_or_4_seconds; requires ego_progress>5m",
            "pedestrian_cross": "distance_threshold_only",
        }[recipe["family"]]
        validate_case_data["ego_spawn"]["z"] += 0.5
        distance = recipe["parameters"]["distance"]
        index = round(distance)
        npc = copy.deepcopy(route[index])
        npc["z"] += 0.5
        if is_ped:
            yaw_rad = math.radians(npc["yaw"])
            rx_u, ry_u = -math.sin(yaw_rad), math.cos(yaw_rad)
            candidates = []
            for lat_off in (3.8, 5.2, 6.5):
                cand = copy.deepcopy(npc)
                cand["x"] += lat_off * rx_u
                cand["y"] += lat_off * ry_u
                cand["z"] = float(route[index].get("z", 0.0)) + 0.8
                cand["yaw"] = ((npc["yaw"] - 90.0 + 180.0) % 360.0) - 180.0
                candidates.append(cand)
            npc = candidates[0]
            validate_case_data["npc_spawn_candidates"] = candidates
        elif recipe["family"] == "cut_in":
            center = self.map.get_waypoint(transform(route[index]).location)
            candidates = []
            for side in ("right", "left"):
                lane = center.get_right_lane() if side == "right" else center.get_left_lane()
                if lane is None or lane.lane_type.name != "Driving" or lane.lane_id * center.lane_id <= 0:
                    continue
                candidate = serialize_transform(lane.transform)
                candidate["z"] += 0.5
                candidates.append({"pose": candidate, "merge_direction": "left" if side == "right" else "right"})
            if not candidates:
                raise RuntimeError("当前路线没有同向相邻车道，无法构造 cut_in")
            npc = candidates[0]["pose"]
            validate_case_data["npc_spawn_candidates"] = [item["pose"] for item in candidates]
            validate_case_data["npc_merge_direction"] = candidates[0]["merge_direction"]
        validate_case_data["npc_spawn"] = npc
        validate_case_data["content_hash"] = canonical_hash({"map": self.map.name, "recipe": recipe, "route": route})
        return validate_case(validate_case_data)

    def run(self, case, recording_dir=None, decision_hook=None, periodic_hook=None, periodic_checkpoint=None, periodic_failure=None, keep_frames=False):
        import carla
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from agents.navigation.behavior_agent import BehaviorAgent
        from agents.navigation.local_planner import RoadOption
        validate_case(case)
        periodic_v2=case.get('periodic',{}).get('schema')=='carla-periodic-control-v2'
        periodic_v3=case.get('periodic',{}).get('schema')=='carla-periodic-control-v3'
        if 'periodic' in case:
            if decision_hook or (case['periodic']['complete'] and periodic_hook) or (not case['periodic']['complete'] and not periodic_hook):
                raise ValueError('周期待运行场景须提供在线hook；完整案例只能重放保存命令')
        elif periodic_hook:
            raise ValueError('缺少周期配置')
        # Declare the policy this run will use *before* checking it, otherwise a behaviour variant
        # is rejected against the constructor's default instead of its own declared policy.
        behavior = (case.get("policy") or {}).get("behavior", "normal")
        perception = (case.get("policy") or {}).get("perception", "ground_truth")
        self.policy = policy_spec(behavior, perception)
        if case["policy"] != self.policy:
            raise ValueError("策略源码指纹或配置不匹配，拒绝用不同策略重放")
        if case["map"] != self.map.name:
            raise ValueError("场景地图与当前地图不匹配；请显式加载对应地图")
        self.require_empty()
        actors, sensors, collision_events, lane_events, background_events = [], [], [], [], []
        camera_queue = queue.Queue() if recording_dir else None
        frame_count = 0
        recording_dir = Path(recording_dir).resolve() if recording_dir else None
        frames_dir = recording_dir / "frames" if recording_dir else None
        if frames_dir:
            frames_dir.mkdir(parents=True, exist_ok=False)
        previous, weather = self.world.get_settings(), self.world.get_weather()
        lights = [(actor, actor.get_state(), actor.is_frozen()) for actor in self.world.get_actors().filter("traffic.traffic_light*")]
        changed = False
        start = time.perf_counter()
        try:
            settings = self.world.get_settings()
            settings.synchronous_mode, settings.fixed_delta_seconds = True, case["dt"]
            if case.get("substepping"):
                # 复现性排查开关：锁定物理子步，减少 Chaos 求解器在多线程下的逐次漂移。
                # 只在 case 显式声明时启用，避免改动历史实验的物理设定。
                settings.substepping = True
                settings.max_substep_delta_time = 0.01
                settings.max_substeps = 10
            if periodic_v2 or periodic_v3:
                for key,value in case['periodic']['physics'].items():setattr(settings,key,value)
            self.world.apply_settings(settings)
            changed = True
            self.world.set_weather(carla.WeatherParameters(**case["weather"]))
            if case.get("traffic_lights") == "fixed_green_for_isolated_interaction":
                for light, _, _ in lights:
                    light.set_state(carla.TrafficLightState.Green)
                    light.freeze(True)
            # Rule dimension (optional): hold the nearest stop line ahead of the ego red.
            rule_stop_progress = rule_crossing = rule_light = None
            rule_spec = case.get("rule") or {}
            if rule_spec.get("hold_red_nearest"):
                from .criteria import RULE_V1
                # Align the stop line by arc length along the route, not by a straight projection
                # from the spawn: on a curved route the straight-line projection reported a light
                # 67 m ahead as 6.9 m ahead and flagged a phantom crossing at t=1.95 s.
                route_poses = case["route"]
                best = None
                for light, _, _ in lights:
                    for waypoint in light.get_stop_waypoints():
                        loc = waypoint.transform.location
                        nearest_index = None
                        nearest_distance = None
                        for index, pose in enumerate(route_poses):
                            distance = math.dist((loc.x, loc.y), (pose["x"], pose["y"]))
                            if nearest_distance is None or distance < nearest_distance:
                                nearest_distance, nearest_index = distance, index
                        if nearest_distance is None or nearest_distance > RULE_V1['lateral_tolerance_m']:
                            continue
                        if nearest_index is None or nearest_index < RULE_V1['min_stop_index']:
                            continue
                        if best is None or nearest_index < best[0]:
                            best = (float(nearest_index), light)
                if best is None:
                    raise RuntimeError("规则维度要求路线前方有停止线，但未找到")
                rule_stop_progress, rule_light = best
                rule_light.set_state(carla.TrafficLightState.Red)
                rule_light.freeze(True)
            library = self.world.get_blueprint_library()
            multi = case["schema"] == "carla-test-case-v2"
            specs = case["actors"] if multi else [{"id": "npc", "role": case["recipe"]["family"],
                "blueprint": case["npc_blueprint"], "spawn": case["npc_spawn"],
                "cruise_speed_mps": case["recipe"]["parameters"].get("npc_speed", 0)}]
            by_id, actual_spawns = {}, {}
            for name, bp_name, spawn in [("ego", case["ego_blueprint"], case["ego_spawn"]),
                    *((s["id"], s["blueprint"], s["spawn"]) for s in specs)]:
                bp = library.find(bp_name)
                if bp.has_attribute("role_name"):
                    bp.set_attribute("role_name", "suite_" + name)
                if bp.has_attribute("is_invincible"):
                    bp.set_attribute("is_invincible", "false")
                if bp.has_attribute("color"):
                    bp.set_attribute("color", "40,120,200" if name == "ego" else "200,70,40")
                candidates = case.get("npc_spawn_candidates", [spawn]) if not multi and name == "npc" else [spawn]
                actor = None
                for candidate in candidates:
                    actor = self.world.try_spawn_actor(bp, transform(candidate))
                    if actor is not None:
                        actual_spawns[name] = candidate
                        break
                if actor is None:
                    raise RuntimeError(f"{name} 出生失败：地图位置或演员碰撞无效")
                actors.append(actor)
                by_id[name] = actor
            ego = by_id["ego"]
            # Longitudinal danger requires closing speed. Without an initial velocity the ego
            # always starts from standstill and no scenario can produce a short time headway.
            initial_speeds = case.get("initial_speed") or {}
            for role, vehicle in by_id.items():
                speed = initial_speeds.get(role)
                if "walker" in vehicle.type_id:
                    continue  # walkers have no set_target_velocity
                if isinstance(speed, (int, float)) and speed > 0:
                    forward = vehicle.get_transform().rotation.get_forward_vector()
                    vehicle.set_target_velocity(carla.Vector3D(
                        x=forward.x * speed, y=forward.y * speed, z=0.0))
            for aid, vehicle in by_id.items():
                if aid == "ego":
                    continue
                def capture(event, actor_id=aid):
                    background_events.append({"frame": event.frame, "timestamp": event.timestamp,
                        "actor_role_id": actor_id, "other_id": event.other_actor.id,
                        "other_type": event.other_actor.type_id})
                sensor = self.world.spawn_actor(library.find("sensor.other.collision"), carla.Transform(), attach_to=vehicle)
                sensor.listen(capture)
                sensors.append(sensor)
            for _ in range(20):
                for vehicle in actors:
                    if "walker" not in vehicle.type_id:
                        vehicle.apply_control(carla.VehicleControl(brake=1))
                self.world.tick()
            # 所有车辆从静止开始；不篡改 ego 的反应时间或控制输出。
            initial_valid = all(a.get_location().distance(b.get_location()) > 7
                                for i, a in enumerate(actors) for b in actors[i + 1:])
            for bp, listener in [("sensor.other.collision", lambda e: collision_events.append({
                    "frame": e.frame, "timestamp": e.timestamp, "other_id": e.other_actor.id,
                    "other_type": e.other_actor.type_id})),
                    ("sensor.other.lane_invasion", lambda e: lane_events.append({
                        "frame": e.frame, "timestamp": e.timestamp,
                        "markings": [str(x.type) for x in e.crossed_lane_markings]}))]:
                sensor = self.world.spawn_actor(library.find(bp), carla.Transform(), attach_to=ego)
                sensor.listen(listener)
                sensors.append(sensor)
            if camera_queue is not None:
                camera_bp = library.find("sensor.camera.rgb")
                camera_bp.set_attribute("image_size_x", "960")
                camera_bp.set_attribute("image_size_y", "540")
                camera_bp.set_attribute("fov", "80")
                camera_bp.set_attribute("sensor_tick", "0.1")
                camera = self.world.spawn_actor(
                    camera_bp,
                    carla.Transform(carla.Location(x=-9.0, y=0.0, z=6.5),
                                    carla.Rotation(pitch=-18.0, yaw=0.0, roll=0.0)),
                    attach_to=ego)
                camera.listen(camera_queue.put)
                sensors.append(camera)
            agent = BehaviorAgent(ego, behavior=behavior, opt_dict={}, map_inst=self.map)
            if perception == "los_occluded":
                orig_detect = agent._vehicle_obstacle_detected

                def _los_filtered_detect(vehicle_list=None, *d_args, **d_kwargs):
                    if vehicle_list is not None:
                        e_tf = ego.get_transform()
                        e_fwd = e_tf.get_forward_vector()
                        vehicle_list = filter_occluded_vehicles(
                            e_tf.location, (e_fwd.x, e_fwd.y), list(vehicle_list))
                    return orig_detect(vehicle_list, *d_args, **d_kwargs)

                agent._vehicle_obstacle_detected = _los_filtered_detect
            plan = [(self.map.get_waypoint(transform(p).location), RoadOption.LANEFOLLOW) for p in case["route"]]
            agent.set_global_plan(plan)
            controllers = {}
            merge_ids = ({e["actor"] for e in case["events"] if e["action"]["type"] == "merge"}
                         if multi else ({"npc"} if case["recipe"]["family"] == "cut_in" else set()))
            # v2 uses lane-following PID for every NPC, including before an event.
            for aid in (set(by_id) - {"ego"} if multi else merge_ids):
                from agents.navigation.controller import VehiclePIDController
                profile=case['periodic']['controller'] if (periodic_v2 or periodic_v3) else {
                    'lateral':{"K_P":0.8,"K_D":0.08,"K_I":0.02},'longitudinal':{"K_P":0.8,"K_D":0.1,"K_I":0.02},
                    'max_brake':0.6,'max_throttle':0.6,'max_steering':0.45}
                controllers[aid] = VehiclePIDController(by_id[aid],args_lateral=profile['lateral'],
                    args_longitudinal=profile['longitudinal'],max_brake=profile['max_brake'],
                    max_throttle=profile['max_throttle'],max_steering=profile['max_steering'])
            origin = transform(case["route"][0]).location
            yaw = math.radians(case["route"][0]["yaw"])
            fx, fy, rx, ry = math.cos(yaw), math.sin(yaw), -math.sin(yaw), math.cos(yaw)
            params, family = case["recipe"]["parameters"], case["recipe"]["family"]
            rows, min_clearance, min_ttc, triggered, event_time = [], float("inf"), None, False, None
            warmup_s = float(case.get("warmup_s") or 0.0)
            # The 4 s fallback used to fire as soon as the warm-up gate lifted, which flattened
            # every warmup_s below 4 s into the same scenario. It is now a case parameter.
            trigger_deadline_s = float(case.get("trigger_deadline_s", 4.0))
            # When given, the hazard starts on this explicit clock instead of on a distance
            # condition, so the warm-up length (speed) and the hazard timing are orthogonal.
            trigger_at_s = case.get("trigger_at_s")
            cut_in_entered_lane = False
            scheduler = EventScheduler(case["events"]) if multi else None
            event_log, completed, active = [], {}, {}
            actor_metrics = {s["id"]: {"role": s["role"], "min_clearance_proxy_m": float("inf"),
                "min_ttc_s": None, "entered_ego_lane_after_trigger": False} for s in specs}
            merge_started = set()
            last_ego_brake = 0.0
            lane_offsets = {s["id"]: (s["spawn"]["x"] - origin.x) * rx +
                            (s["spawn"]["y"] - origin.y) * ry for s in specs}
            max_pre_event_deviation = {s["id"]: 0.0 for s in specs}
            extents = {aid: (by_id[aid].bounding_box.extent.x, by_id[aid].bounding_box.extent.y) for aid in actor_metrics}
            safety = case.get("npc_safety", {**NPC_SAFETY, "mode": "off"})
            guard_log = []
            continuation = case.get("continuation")
            periodic_config = case.get('periodic')
            periodic_session = None
            if periodic_config:
                from .performance import PerformanceMonitor
                from .periodic import (PeriodicSession, LIMITS, traffic_context, execution_feedback,
                    guard_escalation)
                from .criteria import (evaluate as evaluate_criteria, stagnation as stagnation_report,
                    avoidability as avoidability_report, passage_opportunity as passage_report)
                performance = PerformanceMonitor(case['dt'], periodic_config['metric_config'],
                    periodic_config.get('rss'))
            gate_config = periodic_config.get('gate') if periodic_v3 else None
            gate = (StopGate(dwell_s=gate_config['dwell_s'], enter_speed=gate_config['enter_speed_mps'],
                leave_speed=gate_config['leave_speed_mps']) if gate_config else StopGate())
            # v3 replay decides on the case's stored absolute clock instead of this run's gate.
            periodic_clock = None
            gate_stopped_at_first_decision = None
            if periodic_v3 and periodic_config.get('reference_state') and not periodic_hook:
                periodic_clock = round(periodic_config['reference_state']['time_s'], 4)
            fork_state, comparison, lifecycle = None, None, None
            decision_source = None
            decision_wall_s, stop_reason = 0.0, "time_budget"
            max_time = case["horizon"] + (continuation["duration_s"] if continuation else periodic_config['duration_s'] if periodic_config else 0)
            deadline = max_time
            t0 = self.world.get_snapshot().timestamp.elapsed_seconds
            current_frame = self.world.get_snapshot().frame
            start_frame = current_frame
            font_path = Path("C:/Windows/Fonts/arial.ttf")
            font = ImageFont.truetype(str(font_path), 20) if font_path.is_file() else ImageFont.load_default()

            def drain_camera():
                nonlocal frame_count
                if camera_queue is None:
                    return
                while True:
                    try:
                        image = camera_queue.get_nowait()
                    except queue.Empty:
                        break
                    pixels = np.frombuffer(image.raw_data, dtype=np.uint8).reshape(
                        (image.height, image.width, 4))
                    frame = Image.fromarray(np.ascontiguousarray(pixels[:, :, :3][:, :, ::-1]))
                    draw = ImageDraw.Draw(frame)
                    seconds = max(0.0, image.timestamp - t0)
                    label = f"{case['id']} | {family} | t={seconds:05.2f}s"
                    draw.rounded_rectangle((14, 12, 540, 48), radius=8, fill=(12, 18, 24))
                    draw.text((26, 18), label, fill=(245, 245, 245), font=font)
                    if collision_events or background_events:
                        draw.rounded_rectangle((744, 12, 944, 48), radius=8, fill=(120, 18, 18))
                        draw.text((752, 18), "EGO CONTACT" if collision_events else "NPC CONTACT", fill=(255, 255, 255), font=font)
                    frame.save(frames_dir / f"frame_{frame_count:06d}.png")
                    frame_count += 1

            for step in range(round(max_time / case["dt"]) + 1):
                drain_camera()
                t = (current_frame - start_frame) * case["dt"]
                e, ev = ego.get_location(), ego.get_velocity()
                if periodic_config:
                    previous_ego_control=ego.get_control(); observed_ego_accel=ego.get_acceleration()
                    npc_execution={}
                speed = math.hypot(ev.x, ev.y)
                progress = (e.x - origin.x) * fx + (e.y - origin.y) * fy
                if rule_stop_progress is not None:
                    from .criteria import signal_violation
                    frame_rule = signal_violation(progress, rule_stop_progress,
                        rule_light.get_state() == carla.TrafficLightState.Red)
                    if frame_rule and frame_rule['crossed'] and rule_crossing is None:
                        rule_crossing = {'time_s': round(t, 4),
                                         'progress_m': round(progress, 4),
                                         'stop_progress_m': round(rule_stop_progress, 4),
                                         'violation': frame_rule['violation'],
                                         'overshoot_m': frame_rule['overshoot_m']}
                states = {}
                for spec in specs:
                    aid, npc = spec["id"], by_id[spec["id"]]
                    n, nv = npc.get_location(), npc.get_velocity()
                    longitudinal = (n.x - e.x) * fx + (n.y - e.y) * fy
                    lateral = (n.x - e.x) * rx + (n.y - e.y) * ry
                    route_lateral = (n.x - origin.x) * rx + (n.y - origin.y) * ry
                    clearance = max(abs(longitudinal) - ego.bounding_box.extent.x - npc.bounding_box.extent.x,
                                    abs(lateral) - ego.bounding_box.extent.y - npc.bounding_box.extent.y)
                    ttc = None
                    if abs(lateral) < 1.5 and longitudinal > 0:
                        closing = (ev.x - nv.x) * fx + (ev.y - nv.y) * fy
                        bumper_gap = longitudinal - ego.bounding_box.extent.x - npc.bounding_box.extent.x
                        if closing > 0.1 and bumper_gap > 0:
                            ttc = bumper_gap / closing
                            min_ttc = ttc if min_ttc is None else min(ttc, min_ttc)
                    min_clearance = min(clearance, min_clearance)
                    metrics = actor_metrics[aid]
                    metrics["min_clearance_proxy_m"] = min(metrics["min_clearance_proxy_m"], clearance)
                    if ttc is not None:
                        metrics["min_ttc_s"] = ttc if metrics["min_ttc_s"] is None else min(ttc, metrics["min_ttc_s"])
                    if aid in merge_started and abs(route_lateral) <= 0.8:
                        metrics["entered_ego_lane_after_trigger"] = True
                    states[aid] = {"x": n.x, "y": n.y, "speed_mps": math.hypot(nv.x, nv.y),
                        "longitudinal_m": longitudinal, "lateral_m": lateral,
                        "route_lateral_m": route_lateral, "clearance_proxy_m": clearance, "ttc_s": ttc,
                        "accel_world": {"x": float(npc.get_acceleration().x),
                                        "y": float(npc.get_acceleration().y)},
                        "yaw_deg": float(npc.get_transform().rotation.yaw)}
                    if periodic_config:
                        npc_angle=math.radians(npc.get_transform().rotation.yaw)-yaw
                        ego_angle=math.radians(ego.get_transform().rotation.yaw)-yaw
                        def projected(box, angle):
                            return (box.extent.x*abs(math.cos(angle))+box.extent.y*abs(math.sin(angle)),
                                    box.extent.x*abs(math.sin(angle))+box.extent.y*abs(math.cos(angle)))
                        ego_half,ego_width=projected(ego.bounding_box,ego_angle)
                        npc_half,npc_width=projected(npc.bounding_box,npc_angle)
                        states[aid].update(bumper_gap_m=longitudinal-ego_half-npc_half,
                            closing_speed_mps=(ev.x-nv.x)*fx+(ev.y-nv.y)*fy,
                            combined_half_width_m=ego_width+npc_width, projected_half_length_m=npc_half,
                            yaw_deg=npc.get_transform().rotation.yaw)
                    if multi and aid not in active:
                        max_pre_event_deviation[aid] = max(max_pre_event_deviation[aid], abs(route_lateral - lane_offsets[aid]))
                if not multi:
                    npc, state = by_id["npc"], states["npc"]
                    longitudinal, lateral = state["longitudinal_m"], state["lateral_m"]
                    n, nv = npc.get_location(), npc.get_velocity()
                    if family == "cut_in" and abs(lateral) <= 0.8:
                        cut_in_entered_lane = True
                if not multi and not triggered and family != "stopped_vehicle" and progress > 5 and (
                        (isinstance(trigger_at_s, (int, float)) and t >= trigger_at_s)
                        or (trigger_at_s is None and not (warmup_s and t < warmup_s)
                            and (0 < longitudinal <= params["trigger_distance"]
                                 or t >= trigger_deadline_s))):
                    triggered, event_time = True, t
                if periodic_config:
                    ea=observed_ego_accel; ego_yaw=math.radians(ego.get_transform().rotation.yaw)
                    metric_sample=performance.sample(t,ea.x*math.cos(ego_yaw)+ea.y*math.sin(ego_yaw),states,
                        bool(collision_events),bool(collision_events or background_events),ego_speed_mps=speed,
                    ego_yaw_deg=ego.get_transform().rotation.yaw)
                if multi:
                    for aid, state in states.items():
                        state["merging"] = aid in merge_ids or (
                            periodic_session is not None
                            and periodic_session.actions.active[aid]['type'] == 'merge')
                    for event in scheduler.advance(t, progress, last_ego_brake, states):
                        active[event["actor"]] = event
                        if event["action"]["type"] == "merge":
                            merge_started.add(event["actor"])
                        event_log.append({"event_id": event["id"], "actor": event["actor"], "time_s": t,
                            "state": "started", "ego_progress_m": progress, "ego_previous_brake": last_ego_brake,
                            "actor_state": dict(states[event["actor"]])})
                    triggered = bool(scheduler.started)
                    event_time = min(scheduler.started.values()) if triggered else None
                    if (decision_hook or continuation or periodic_config) and fork_state is None:
                        all_complete = len(completed) == len(case["events"])
                        if periodic_clock is not None:
                            # Stored absolute clock: decide at the recorded times even if this
                            # run's own stop detection lands a frame or two away.
                            ready = t >= periodic_clock - case['dt'] / 2
                        elif periodic_v3 and periodic_config['start_mode'] == 'events_complete':
                            ready = all_complete
                        else:
                            ready = gate.ready(t, speed, states, all_complete)
                        if periodic_v3 and periodic_clock is None and ready:
                            # Snap the live fork forward to the interval grid so gate jitter
                            # cannot shift the whole decision schedule between runs.
                            grid = periodic_config['interval_s']
                            snapped = math.ceil(round(t / grid, 6) - 1e-9) * grid
                            ready = t >= snapped - case['dt'] / 2
                        if ready and not (collision_events or background_events):
                            fork_state = {"time_s": round(t, 4), "progress_m": progress,
                                "vehicles": {"ego": {"x": e.x, "y": e.y, "speed_mps": speed,
                                    "yaw_deg": ego.get_transform().rotation.yaw}, **{
                                    aid: {"x": state["x"], "y": state["y"], "speed_mps": state["speed_mps"],
                                          "yaw_deg": by_id[aid].get_transform().rotation.yaw}
                                    for aid, state in states.items()}},
                                "events_completed": sorted(completed)}
                            if decision_hook:
                                # No world.tick while the model is called. Controller state remains live.
                                before_decision = time.perf_counter()
                                decision_source = decision_hook(copy.deepcopy({"snapshot": fork_state, "recent_trace": rows[-40:]}))
                                decision_wall_s = time.perf_counter() - before_decision
                                stop_reason = "decision_node_captured"
                                break
                            if periodic_config:
                                reference=periodic_config['reference_state'] or fork_state
                                comparison=compare_states(reference,fork_state,LIMITS)
                                if periodic_clock is not None:
                                    # The gate is a checked precondition on the absolute clock,
                                    # not the thing that decides when to start.
                                    gate_stopped_at_first_decision = gate.satisfied(speed, states, all_complete)
                                elif not comparison['within_tolerance']:
                                    stop_reason='fork_state_mismatch';break
                                initial={s['id']: ({'type':'brake','value':active[s['id']]['action']['value']}
                                    if active[s['id']]['action']['type']=='brake' else {'type':'follow','speed_mps':min(s['cruise_speed_mps'],7)}) for s in specs}
                                periodic_session=PeriodicSession(periodic_config,case['dt'],reference,initial,states,periodic_hook)
                                deadline=t+periodic_config['duration_s']
                            else:
                                comparison = compare_states(continuation["reference_state"], fork_state, continuation["tolerances"])
                                if not comparison["within_tolerance"]:
                                    stop_reason = "fork_state_mismatch"
                                    break
                                lifecycle = ActionLifecycle(continuation["proposal"], t)
                                deadline = t + continuation["duration_s"]
                            for aid, event in active.items():
                                event_log.append({"time_s": t, "actor": aid, "event_id": event["id"],
                                    "state": "released" if event["id"] in completed else "cancelled", "reason": "online_continuation"})
                        elif t >= case["horizon"] - 1e-9:
                            stop_reason = "decision_node_not_reached"
                            break
                    if lifecycle:
                        lifecycle.advance(t, states)
                    if periodic_session and not (collision_events or background_events):
                        offset=round((t-periodic_session.schedule_time)/case['dt'])
                        if periodic_session.due(offset):
                            observed={'time_s':round(t,4),'progress_m':progress,
                                'vehicles':{'ego':{'x':e.x,'y':e.y,'speed_mps':speed,'yaw_deg':ego.get_transform().rotation.yaw},
                                    **{aid:{k:s[k] for k in ('x','y','speed_mps','yaw_deg')} for aid,s in states.items()}},
                                'events_completed':sorted(completed),'traffic_context':traffic_context(states)}
                            if periodic_v2 or periodic_v3:
                                observed['execution_feedback']=execution_feedback(rows,t)
                            def stamp():
                                snap=self.world.get_snapshot()
                                return {'frame':snap.frame,'elapsed_seconds':snap.timestamp.elapsed_seconds}
                            phase_metrics=performance.summary(start_s=fork_state['time_s'])
                            # Payload trimming: the static criteria spec and the RSS assumption
                            # block are constants the prompt already describes, so they belong in
                            # the saved result, not in every paid request.
                            recent=performance.summary(1.0)
                            for block in (recent, phase_metrics):
                                (block.get('safety') or {}).pop('rss_assumptions', None)
                            phase_criteria=evaluate_criteria(phase_metrics)
                            phase_criteria.pop('criteria', None)
                            record=periodic_session.decide(offset,observed,{'recent':recent,
                                'online_phase':phase_metrics,'criteria':phase_criteria,
                                'stagnation':stagnation_report(rows,fork_state['time_s'],
                                    progress-fork_state['progress_m']),
                                'avoidability':avoidability_report(rows,fork_state['time_s'],
                                    periodic_config.get('rss')),
                                'passage':passage_report(rows,fork_state['time_s'],
                                    periodic_config.get('rss'))},stamp)
                            if periodic_checkpoint:periodic_checkpoint(record)
                ego_control = agent.run_step()
                ego.apply_control(ego_control)
                last_ego_brake = ego_control.brake
                if multi:
                    for spec in specs:
                        aid = spec["id"]
                        npc, state = by_id[aid], states[aid]
                        event = active.get(aid)
                        action = event["action"] if event else None
                        replacement = lifecycle.active.get(aid)["action"] if lifecycle and aid in lifecycle.active else None
                        if periodic_session:
                            replacement=periodic_session.actions.active[aid]
                        if replacement:
                            action = replacement
                        if action and action["type"] in ("brake", "hold"):
                            control=carla.VehicleControl(brake=action.get("value", 1.0))
                            npc.apply_control(control)
                            requested_speed=slew_speed=limited_speed=blocker=None
                            done = not replacement and event is not None and state["speed_mps"] <= 0.3 and t > scheduler.started[event["id"]]
                        else:
                            # Straight-road templates follow the compiled route offset. A nearest
                            # waypoint at a junction can jump to a turning lane before the event.
                            online_merge = bool(periodic_session and replacement
                                                and replacement.get("type") == "merge")
                            is_evade = bool(action and action.get("type") == "evade")
                            if is_evade:
                                # 单帧把目标偏移从 0 阶跃到 3.5 m 会让 PID 在 7.3 m/s 下
                                # 产生 3.19–10.14 m/s² 的横向尖峰（实测），全部超出 3.0 包络。
                                # 改为余弦 S 型：两端横向速度与加速度均为 0，峰值可控。
                                target_offset = float(action.get("offset_m", 3.5))
                                t_evade0 = scheduler.started.get(event["id"], t) if event else t
                                tau = min(1.0, max(0.0, (t - t_evade0) / EVADE_RAMP_DURATION_S))
                                offset = 0.5 * target_offset * (1.0 - math.cos(math.pi * tau))
                            else:
                                offset = 0.0 if action else lane_offsets[aid]
                            # A merging car needs a smooth 10 m lookahead: aiming 1.5 m ahead
                            # from a 3.5 m lateral offset demands a ~67 deg heading, and even
                            # 9 m at 6 m/s can peak around 3.1 m/s^2. A 10 m lookahead keeps peak
                            # lateral acceleration inside the 3.0 m/s^2 physical envelope.
                            lookahead = (14.0 if is_evade
                                         else (10.0 if (action and action["type"] == "merge") else 6.0))
                            target = transform(straight_target_pose(case["route"], npc.get_location(), offset,
                                lookahead=lookahead))
                            target_wp = SimpleNamespace(transform=target)
                            target_speed = min(spec["cruise_speed_mps"], 7) if actor_metrics[aid]["entered_ego_lane_after_trigger"] else spec["cruise_speed_mps"]
                            if warmup_s and t < warmup_s and not action and abs(lane_offsets[aid]) < 0.8:
                                # Convoy warm-up for a same-lane lead occluder: match the ego's speed
                                # so the ego closes in smoothly until warm-up finishes.
                                target_speed = max(1.0, min(spec["cruise_speed_mps"], speed))
                            if replacement:
                                target_speed = replacement.get("speed_mps", spec["cruise_speed_mps"])
                            if periodic_session:
                                target_speed=periodic_session.actions.speed_target(aid,state['speed_mps'],case['dt'])
                            requested_speed=replacement.get('speed_mps') if periodic_session else target_speed
                            slew_speed=target_speed
                            limited_speed, blocker = background_speed_limit(aid, states, extents, target_speed, safety)
                            # VehiclePIDController takes km/h; recipes and traces use m/s.
                            control = controllers[aid].run_step(limited_speed * 3.6, target_wp)
                            if blocker and periodic_v3:
                                # Continuous escalation: no threshold to flip on a float difference.
                                guard = guard_escalation(state["speed_mps"] - limited_speed,
                                    periodic_config['guard'])
                                if guard > 0:
                                    control.brake = max(control.brake, guard)
                                    control.throttle = control.throttle * max(
                                        0.0, 1.0 - guard / periodic_config['guard']['max_brake'])
                            elif blocker and state["speed_mps"] > limited_speed + 0.1:
                                control.throttle = 0.0
                                control.brake = max(control.brake, 0.85)
                            if is_evade:
                                control.steer = max(-EVADE_STEER_LIMIT,
                                                    min(EVADE_STEER_LIMIT, control.steer))
                            npc.apply_control(control)
                            if blocker:
                                guard_log.append({"time_s": t, "actor": aid, "blocker": blocker,
                                    "target_speed_mps": limited_speed, "brake": control.brake})
                            done = (abs(state["route_lateral_m"] - offset) <= 1.0 if is_evade
                                    else (bool(action) and actor_metrics[aid]["entered_ego_lane_after_trigger"]))
                        if periodic_config:
                            npc_execution[aid]={'actual_speed_mps':state['speed_mps'],'requested_speed_mps':requested_speed,
                                'slew_speed_mps':slew_speed,'limited_speed_mps':limited_speed,'guard_blocker':blocker,
                                'action':copy.deepcopy(action),'command':{'throttle':control.throttle,'brake':control.brake,'steer':control.steer}}
                        if not lifecycle and not periodic_session and event and done and event["id"] not in completed:
                            completed[event["id"]] = t
                            event_log.append({"event_id": event["id"], "actor": aid, "state": "completed", "time_s": t})
                elif family == "pedestrian_cross":
                    # CARLA walkers take WalkerControl, not VehicleControl: calling the vehicle API
                    # on a walker raises a signature error and the whole scenario is lost.
                    # Walk toward the ego's lane center (opposite the walker's lateral offset) with
                    # a 0.6 s cosine ramp so the onset acceleration stays inside the 3.0 m/s^2 envelope.
                    walk_speed = float(params.get("walk_speed", 1.4))
                    if triggered:
                        elapsed = max(0.0, t - (event_time if event_time is not None else t))
                        ramp = 0.5 * (1.0 - math.cos(math.pi * min(1.0, elapsed / 0.6)))
                        sign = -1.0 if lateral >= 0 else 1.0
                        npc.apply_control(carla.WalkerControl(
                            direction=carla.Vector3D(x=sign * rx, y=sign * ry, z=0.0),
                            speed=walk_speed * ramp, jump=False))
                    else:
                        npc.apply_control(carla.WalkerControl(
                            direction=carla.Vector3D(x=0.0, y=0.0, z=0.0),
                            speed=0.0, jump=False))
                elif family == "lead_brake":
                    if triggered:
                        npc.apply_control(carla.VehicleControl(brake=params["brake"]))
                    elif warmup_s and t < warmup_s:
                        # Convoy during warm-up: the lead tracks the ego's speed so the initial gap
                        # is preserved and the hazard is the brake itself, not a visibly slow car
                        # ahead that the ego can see coming.
                        npc_speed = math.hypot(nv.x, nv.y)
                        npc.apply_control(carla.VehicleControl(
                            throttle=max(0, min(0.7, 0.2 + 0.25 * (speed - npc_speed)))))
                    else:
                        npc_speed = math.hypot(nv.x, nv.y)
                        npc.apply_control(carla.VehicleControl(throttle=max(0, min(0.7, 0.2 + 0.25 * (params["npc_speed"] - npc_speed)))))
                elif family == "stopped_vehicle":
                    npc.apply_control(carla.VehicleControl(brake=1, hand_brake=True))
                else:
                    npc_wp = self.map.get_waypoint(n)
                    if triggered and not cut_in_entered_lane:
                        # 目标点必须锚定在 NPC 自己沿路线的位置上，指向自车车道中心（偏移 0）。
                        # 旧实现把目标设为 ego 的位置：ego 更快（7.2 vs 3.5 m/s），目标随之逃离，
                        # NPC 的转向角迅速衰减，永远进不了自车车道（实测 93/231 运行因此无效）。
                        target = transform(straight_target_pose(
                            case["route"], npc.get_location(), 0.0, lookahead=10.0))
                        target_wp = SimpleNamespace(transform=target)
                    else:
                        target_wp = npc_wp
                        next_points = target_wp.next(4.0)
                        if next_points:
                            target_wp = next_points[0]
                    # 单位说明：params["npc_speed"] 沿 v1 遗留语义直接作为 PID 的目标速度
                    # 传入（控制器按 km/h 解释），故 12.6 表示 12.6 km/h = 3.5 m/s，
                    # 不是 12.6 m/s。v2 多车路径已经改成 limited_speed * 3.6，此处保持
                    # v1 语义以便历史案例可重放（改变它会改变全部既有 cut_in 样本）。
                    lane_change_speed = min(params["npc_speed"], 7.0) if cut_in_entered_lane else params["npc_speed"]
                    if warmup_s and t < warmup_s:
                        # Convoy warm-up: the lead tracks the ego's speed so the gap is kept and
                        # the hazard is not telegraphed by a visibly slow car ahead.
                        lane_change_speed = max(1.0, min(params["npc_speed"], speed))
                    # Preserve v1 speed semantics for historical case replay.
                    npc.apply_control(controllers["npc"].run_step(lane_change_speed, target_wp))
                    post_entry_brake = case.get("post_entry_brake")
                    if cut_in_entered_lane and isinstance(post_entry_brake, (int, float)) \
                            and post_entry_brake > 0:
                        # The lateral manoeuvre has finished, so the hazard now comes from braking.
                        # Overriding in the same tick keeps the two phases separate: each one stays
                        # inside the vehicle envelope and can be verified.
                        npc.apply_control(carla.VehicleControl(brake=float(post_entry_brake)))
                row = {"time_s": round(t, 4), "frame": current_frame,
                    "ego_x": e.x, "ego_y": e.y, "ego_speed_mps": speed,
                    "progress_m": progress, "lateral_offset_m": (e.x - origin.x) * rx + (e.y - origin.y) * ry,
                    "clearance_proxy_m": min(s["clearance_proxy_m"] for s in states.values()),
                    "ego_brake": ego_control.brake, "ego_previous_brake": rows[-1]["ego_brake"] if rows else 0.0,
                    "ego_throttle": ego_control.throttle, "event_triggered": triggered}
                if multi:
                    row.update({"actors": states, "started_events": dict(scheduler.started)})
                    if lifecycle:
                        row["continuation_actions"] = copy.deepcopy(lifecycle.active)
                else:
                    row.update({"npc_x": n.x, "npc_y": n.y, "npc_speed_mps": math.hypot(nv.x, nv.y),
                        "npc_longitudinal_m": longitudinal, "npc_lateral_m": lateral,
                        "npc_accel_world": ({"x": float(by_id["npc"].get_acceleration().x),
                                             "y": float(by_id["npc"].get_acceleration().y)}
                                            if "npc" in by_id else None),
                        "npc_yaw_deg": (float(by_id["npc"].get_transform().rotation.yaw)
                                         if "npc" in by_id else None)})
                rows.append(row)
                if periodic_config:
                    row['performance']=metric_sample
                    row['periodic_actions']=copy.deepcopy(periodic_session.actions.active) if periodic_session else None
                    row['ego_observation']={'velocity_world_mps':{'x':ev.x,'y':ev.y,'z':ev.z},
                        'acceleration_world_mps2':{'x':observed_ego_accel.x,'y':observed_ego_accel.y,'z':observed_ego_accel.z},
                        'yaw_deg':ego.get_transform().rotation.yaw,
                        'previous_control':{'throttle':previous_ego_control.throttle,'brake':previous_ego_control.brake,'steer':previous_ego_control.steer}}
                    row['ego_next_control']={'throttle':ego_control.throttle,'brake':ego_control.brake,'steer':ego_control.steer}
                    row['npc_execution']=npc_execution
                if collision_events or (periodic_config and background_events) or agent.done() or t >= deadline - 1e-9:
                    stop_reason = "ego_collision" if collision_events else 'background_collision' if periodic_config and background_events else "route_complete" if agent.done() else "time_budget"
                    break
                current_frame = self.world.tick()
            final_frame = current_frame
            # 传感器可能异步送达；额外 tick 只排空，并按场景帧范围过滤事件。
            for _ in range(3):
                ego.apply_control(carla.VehicleControl(brake=1))
                self.world.tick()
                drain_camera()
            drain_camera()
            def relative_event(event):
                item = dict(event)
                item["timestamp_since_scenario_start_s"] = max(0.0, item.pop("timestamp") - t0)
                if "other_id" in item:
                    item["other_role_id"] = next((aid for aid, actor in by_id.items() if actor.id == item["other_id"]), None)
                return item
            events = [relative_event(x) for x in collision_events if start_frame <= x["frame"] <= final_frame]
            npc_contacts = [relative_event(x) for x in background_events if start_frame <= x["frame"] <= final_frame]
            npc_pair_contacts = [x for x in npc_contacts if x.get("other_role_id") in actor_metrics]
            npc_environment_contacts = [x for x in npc_contacts if x.get("other_role_id") != "ego"]
            invasions = [relative_event(x) for x in lane_events if start_frame <= x["frame"] <= final_frame]
            event_valid = family == "stopped_vehicle" or triggered
            if family == "cut_in":
                # 侧面接触可能发生在变道中途；碰撞本身足以确认交互已执行到目标阶段。
                event_valid = event_valid and (cut_in_entered_lane or bool(collision_events))
            if multi:
                # An unrelated collision cannot stand in for an unexecuted merge.
                event_valid = len(scheduler.started) == len(case["events"])
                for event in case["events"]:
                    if event["action"]["type"] == "merge":
                        aid = event["actor"]
                        matching_contact = any(x.get("other_role_id") == aid and
                            x["timestamp_since_scenario_start_s"] > scheduler.started.get(event["id"], float("inf"))
                            for x in events)
                        event_valid = event_valid and (actor_metrics[aid]["entered_ego_lane_after_trigger"] or matching_contact)
                event_valid = event_valid and all(value <= 1.0 for value in max_pre_event_deviation.values())
            # Current template specifies merging behind a braking lead, not a secondary crash.
            valid = initial_valid and len(rows) > 2 and event_valid and not npc_environment_contacts
            if continuation:
                valid = valid and lifecycle is not None and bool(comparison and comparison["within_tolerance"])
            if periodic_config:
                valid=valid and periodic_session is not None and bool(comparison and comparison['within_tolerance'])
            labels = []
            if events:
                labels.append("collision_with_vehicle" if any(x["other_type"].startswith("vehicle") for x in events)
                              else "collision_with_static_object")
            if any("Solid" in marking for event in invasions for marking in event["markings"]):
                labels.append("solid_lane_crossing_observed")
            video_info = None
            if recording_dir is not None:
                if frame_count < 2:
                    raise RuntimeError("RGB 相机没有产生足够视频帧")
                ffmpeg = shutil.which("ffmpeg") or r"C:\SoftWare\ffmpeg\bin\ffmpeg.exe"
                video_path = recording_dir / f"{case['id']}.mp4"
                subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", "10",
                    "-i", str(frames_dir / "frame_%06d.png"), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video_path)],
                    check=True, capture_output=True)
                if not video_path.is_file() or video_path.stat().st_size == 0:
                    raise RuntimeError("视频编码未产生有效文件")
                video_info = {"file": str(video_path.relative_to(recording_dir)), "frames": frame_count,
                              "fps": 10, "duration_s": frame_count / 10.0}
                if not keep_frames:
                    # 原始帧只是编码中间产物；确认视频生成后删除。
                    shutil.rmtree(frames_dir)
            result = {"case_id": case["id"], "content_hash": case["content_hash"], "policy": self.policy,
                "valid": valid, "validity": {"initial_separation": initial_valid,
                    "target_event_executed": event_valid,
                    "target_event_semantics": "dependent_state_events" if multi else ("stationary_from_start" if family == "stopped_vehicle" else "triggered"),
                    "cut_in_entered_ego_lane": cut_in_entered_lane if family == "cut_in" else None},
                "failure_labels": labels if valid else [], "collision": bool(events),
                "collision_scope": "ego_only_legacy_field", "ego_collision": bool(events),
                "any_collision": bool(events or npc_contacts),
                "background_collision_events": npc_contacts,
                "background_pair_collision": bool(npc_pair_contacts),
                "background_environment_collision": bool(npc_environment_contacts),
                "collision_events": events, "lane_events": invasions,
                "target_event_time_s": event_time,
                "collision_time_s": events[0]["timestamp_since_scenario_start_s"] if events else None,
                "min_clearance_proxy_m": min_clearance, "min_ttc_s": min_ttc,
                "time_base": "relative_to_scenario_first_frame",
                "progress_m": rows[-1]["progress_m"], "route_complete": agent.done(),
                "low_progress_observation": rows[-1]["progress_m"] < 10,
                "simulated_time_s": (final_frame - start_frame) * case["dt"], "wall_time_s": time.perf_counter() - start,
                "server_version": self.client.get_server_version(), "trace": rows,
                "npc_actual_spawn": actual_spawns.get("npc"),
                "limitations": ["地面真值规则策略，尚非感知端到端 ADS", "横向越实线仅为事件标签，未判定合法避障例外",
                                "碰撞表示测试失效，不自动证明自车责任或可避免性", "未评价红灯/停止线违规"]}
            if multi:
                result.update({"runtime_semantics": "multi-vehicle-events-v2.2-npc-safety", "actors": actor_metrics,
                    "runtime_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "max_pre_event_path_deviation_m": max_pre_event_deviation,
                    "actual_spawns": actual_spawns, "interaction_events": event_log,
                    "npc_safety": safety, "npc_guard": {"intervention_steps": len(guard_log), "trace": guard_log},
                    "preflight": recipe_preflight(case["recipe"], case["horizon"]),
                    "event_diagnostics": event_diagnostics(case["events"], scheduler.started, completed, rows, case["horizon"]),
                    "event_status": [{"id": event["id"], "actor": event["actor"],
                        "started_at_s": scheduler.started.get(event["id"]),
                        "completed_at_s": completed.get(event["id"]),
                        "status": "completed" if event["id"] in completed else ("started" if event["id"] in scheduler.started else "not_triggered")}
                        for event in case["events"]]})
                result["validity"]["pre_event_path_followed"] = all(v <= 1.0 for v in max_pre_event_deviation.values())
                result["validity"]["background_collision_free"] = not npc_environment_contacts
                result["invalid_reasons"] = (["unexpected_background_collision"] if npc_environment_contacts else []) + (
                    ["target_interaction_incomplete"] if not event_valid else [])
                result["limitations"] += ["基于状态的依赖仅证明触发条件满足，不证明自车制动由前车单独导致",
                    "直线路线下的间距/TTC近似；尚未验证任意道路、多车数量和交通合理性",
                    "v2 NPC PID 使用 km/h 转换；v1 加塞保留旧速度语义以支持历史重放"]
            if decision_hook or continuation:
                if lifecycle:
                    lifecycle.finish(rows[-1]["time_s"], "observation_budget_end" if stop_reason == "time_budget" else stop_reason)
                result["branching"] = {"decision_state": fork_state, "prefix_comparison": comparison,
                    "decision_wall_time_s": decision_wall_s, "simulation_paused_during_llm": stop_reason == "decision_node_captured" and decision_source == "llm",
                    "stop_reason": stop_reason, "action_lifecycle": lifecycle.log if lifecycle else [],
                    "scheduled_commands_applied": len(lifecycle.applied) if lifecycle else 0,
                    "ego_progress_after_fork_m": rows[-1]["progress_m"] - fork_state["progress_m"] if lifecycle else None,
                    "evaluation_note": "起步与进度仅为观察；未判断道路已充分释放或异常停滞责任"}
                result["runtime_semantics"] = "multi-vehicle-events-v2.2-branch-lifecycle-v1"
                if continuation and lifecycle is None:
                    result["invalid_reasons"].append(stop_reason)
                if continuation:
                    from .queue_recovery import evaluate_recovery, evaluate_queue_cycles
                    result["branching"]["queue_recovery"] = evaluate_recovery(case, result)
                    result["branching"]["queue_cycles"] = evaluate_queue_cycles(case, result)
                    result["branching"]["evaluation_note"] = "实际近前车与自车再次停稳后重置基准；空间阈值和队列停走分别记录，不作路权或失效判定"
            if video_info is not None:
                result["video"] = video_info
            if periodic_config:
                result['periodic']={'schema':'periodic-execution-v1','reference_state':fork_state,
                    'prefix_comparison':comparison,'decisions':periodic_session.records if periodic_session else [],
                    'lifecycle':periodic_session.actions.log if periodic_session else [],'stop_reason':stop_reason,
                    'ego_progress_after_gate_m':progress-fork_state['progress_m'] if periodic_session else None,
                    'mode':'live' if periodic_hook else 'saved_decision_replay',
                    'decision_clock':('reference_time' if periodic_clock is not None else 'live_fork'),
                    'scheduled_start_s':(periodic_session.schedule_time if periodic_session else None),
                    'gate_stopped_at_scheduled_start':(gate_stopped_at_first_decision
                        if periodic_clock is not None else None)}
                result['execution_feedback']=execution_feedback(rows,rows[-1]['time_s']+case['dt'],
                    window_s=rows[-1]['time_s']+case['dt']-(fork_state['time_s'] if periodic_session else 0))
                result['physics_settings']={key:getattr(settings,key) for key in
                    ('fixed_delta_seconds','substepping','max_substep_delta_time','max_substeps')}
                result['performance']={'config':periodic_config['metric_config'],'summary':performance.summary(),
                    'online_phase':performance.summary(start_s=fork_state['time_s']) if periodic_session else None,
                    'limitations':['纵向20Hz加速度三样本因果平均，jerk由滤波加速度差分；没有完整横向舒适评分',
                        'TTC是路线坐标投影包围框的恒速纵向近似，不能代替实际碰撞或路权判定'], 'failure_claim':None}
                result['performance']['summary']['safety'].update(ego_collision=bool(events),any_collision=bool(events or npc_contacts))
                if periodic_session:
                    phase_ego=[x for x in events if x['timestamp_since_scenario_start_s']>=fork_state['time_s']-1e-6]
                    phase_npc=[x for x in npc_contacts if x['timestamp_since_scenario_start_s']>=fork_state['time_s']-1e-6]
                    result['performance']['online_phase']['safety'].update(ego_collision=bool(phase_ego),any_collision=bool(phase_ego or phase_npc))
                # Criteria run after the collision flags are written, otherwise a real impact
                # could never reach the collision severity level.
                result['failure_evaluation']=evaluate_criteria(result['performance']['online_phase']
                    if periodic_session else result['performance']['summary'])
                result['stagnation']=stagnation_report(rows, fork_state['time_s'] if periodic_session else 0.0,
                    result['periodic']['ego_progress_after_gate_m'])
                result['avoidability']=avoidability_report(rows,
                    fork_state['time_s'] if periodic_session else 0.0,
                    periodic_config.get('rss'))
                result['passage']=passage_report(rows,
                    fork_state['time_s'] if periodic_session else 0.0,
                    periodic_config.get('rss'))
                if rule_stop_progress is not None:
                    result['rule']={'schema':'rule-v1','stop_line_progress_m':round(rule_stop_progress,4),
                        'crossing':rule_crossing,
                        'crossed_while_red':bool(rule_crossing and rule_crossing['violation']),
                        'stopped_before_line':rule_crossing is None,
                        'note':'停止线按自车路线投影对齐；红灯自运行开始即冻结，只判定越过时刻是否红。'}
                result['validity']['no_test_pressure']=result['stagnation'].get('no_test_pressure')
                result['policy']=policy_spec((case.get('policy') or {}).get('behavior','normal'),
                    (case.get('policy') or {}).get('perception','ground_truth'))
                if warmup_s:
                    warm_rows=[row for row in rows if abs((row.get('time_s') or 0)-(warmup_s-1e-6))<0.051]
                    warm_base=warm_rows[-1] if warm_rows else (rows[-1] if rows else {})
                    result['warmup']={'schema':'warmup-v1','warmup_s':warmup_s,
                        'end_speed_mps':round(warm_base.get('ego_speed_mps') or 0.0,3),
                        'end_clearance_m':warm_base.get('clearance_proxy_m'),
                        'target_speed_mps':case.get('warmup_target_speed_mps'),
                        'frames_in_warmup':sum(1 for row in rows if (row.get('time_s') or 0)<warmup_s)}
                result['termination']={'schema':'termination-v1','stop_reason':stop_reason,
                    'rows':len(rows),'t_final_s':round(t,4),'deadline_s':deadline,
                    'agent_done':bool(agent.done()),'collision_events':len(collision_events),
                    'background_events':len(background_events),
                    'note':'why the simulation loop exited; agent_done means the planner reported route exhaustion'}
                from .value import evaluate_result
                result['value']=evaluate_result(result,case)
                result['runtime_semantics']=('multi-vehicle-events-v2.5-periodic-v3' if periodic_v3
                    else 'multi-vehicle-events-v2.4-periodic-v2' if periodic_v2 else 'multi-vehicle-events-v2.3-periodic-v1')
            return result
        except Exception as exc:
            if periodic_failure:
                periodic_failure({'schema':'periodic-partial-evidence-v1','error_type':type(exc).__name__,
                    'error':str(exc),'trace':locals().get('rows',[]),
                    'metrics':locals()['performance'].samples if 'performance' in locals() else [],
                    'decisions':locals()['periodic_session'].records if locals().get('periodic_session') else [],
                    'validity':'incomplete_not_a_failure_verdict'})
            raise
        finally:
            cleanup = run_teardown(self.client, self.world, sensors, actors, weather, lights,
                                   previous, changed)
            finished = locals().get('result')
            if isinstance(finished, dict):
                finished['cleanup'] = cleanup
            if not cleanup['ok']:
                CLEANUP_FAILURES.append(cleanup)
