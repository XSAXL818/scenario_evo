"""SUT 抽象层（P2-M1）：把"被测主车策略"从 `SuiteRuntime` 解耦。

设计不变量
----------
1. `CarlaBehaviorSUT` 在默认参数下的 `spec()` 与历史 `policy_spec(behavior, perception)`
   **完全一致**（同一份 `vendor/carla_python/agents/**` 摘要、同样的键与取值），
   因此 v1 全部历史用例与现有单测保持 100% 兼容。
2. 任何非默认适配器（速度覆写 / 横向预警 / 自定义回调）必须产出**独立 name**，
   且 `source_sha256` 纳入 `scenario_evo/sut.py` 自身内容哈希，
   杜绝"行为已改、指纹未变"的静默混跑。
3. 本模块顶层不 import `carla` / `agents`：`spec()`、`detect_lateral_intrusion()` 等
   纯函数可在无仿真环境下完备单测；CARLA 依赖只在 `reset()` 内部惰性导入。
"""
import hashlib
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = ROOT / "vendor/carla_python/agents"
LOS_TAG = b"::los_occluded_perception_v1"


# --------------------------------------------------------------------------- #
# 溯源指纹
# --------------------------------------------------------------------------- #
def _agents_digest(extra=b""):
    digest = hashlib.sha256()
    for p in sorted(AGENTS_DIR.rglob("*.py")):
        digest.update(str(p.relative_to(AGENTS_DIR)).encode())
        digest.update(p.read_bytes())
    digest.update(extra)
    return digest.hexdigest()


def _sut_self_digest():
    """`sut.py` 自身内容哈希，用于给非默认适配器补充溯源。"""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def policy_spec(behavior="normal", perception="ground_truth"):
    """v1 兼容的策略溯源（与历史实现字节级一致，供 `suite_runtime.policy_spec` 转出）。"""
    if perception == "los_occluded":
        return {
            "name": "BehaviorAgent",
            "behavior": behavior,
            "perception": "los_occluded",
            "source_sha256": _agents_digest(LOS_TAG),
            "configuration": "official_defaults_%s_los_occluded" % behavior,
            "observation": "Line-of-Sight ray-occlusion filtered actor states",
        }
    return {"name": "BehaviorAgent", "behavior": behavior,
            "source_sha256": _agents_digest(),
            "configuration": "official_defaults_%s" % behavior,
            "observation": "CARLA ground-truth actor states"}


# --------------------------------------------------------------------------- #
# 纯几何工具（无 CARLA 依赖，可单测）
# --------------------------------------------------------------------------- #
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


def detect_lateral_intrusion(ego_loc, ego_fwd, npc_loc, npc_vel,
                             lat_dist_trigger_m=4.2, lat_vel_trigger_mps=0.35,
                             long_window_m=(0.0, 22.0)):
    """邻车是否正在向自车车道内横向切入（纯几何，无 CARLA 依赖）。

    在自车局部坐标系下计算纵向 `dx`（沿前向）与横向 `dy`（左正右负），要求：
      - 纵向落在 `long_window_m` 开区间内；
      - 横向距离 `|dy| <= lat_dist_trigger_m`；
      - 横向速度朝车道中心（`dy * v_lat < 0`）且 `|v_lat| >= lat_vel_trigger_mps`。
    """
    fx, fy = float(ego_fwd[0]), float(ego_fwd[1])
    norm = (fx * fx + fy * fy) ** 0.5
    if norm <= 1e-9:
        return False
    fx, fy = fx / norm, fy / norm

    rx, ry = float(npc_loc.x) - float(ego_loc.x), float(npc_loc.y) - float(ego_loc.y)
    dx = rx * fx + ry * fy
    dy = -rx * fy + ry * fx

    vx, vy = float(npc_vel.x), float(npc_vel.y)
    v_lat = -vx * fy + vy * fx

    lo, hi = long_window_m
    if not (lo < dx <= hi):
        return False
    if abs(dy) > lat_dist_trigger_m:
        return False
    if abs(v_lat) < lat_vel_trigger_mps:
        return False
    # 横向速度必须指向车道中心（与当前偏移反号）
    return dy * v_lat < 0.0


# --------------------------------------------------------------------------- #
# 适配器
# --------------------------------------------------------------------------- #
class SUTAdapter:
    """被测主车策略的最小接口。"""

    def spec(self):
        """返回可序列化的策略溯源字典（无 CARLA 依赖）。"""
        raise NotImplementedError

    def reset(self, ego, world, carla_map, plan, case):
        """绑定车辆、世界与全局路线，准备逐帧控制。"""
        raise NotImplementedError

    def step(self, t, ego, world, actors_by_id):
        """推进一帧，返回 `carla.VehicleControl`。"""
        raise NotImplementedError

    def done(self):
        """规划器是否报告路线耗尽。"""
        raise NotImplementedError


class CarlaBehaviorSUT(SUTAdapter):
    """封装官方 `BehaviorAgent`，可选覆写目标速度 / 忽略 OpenDRIVE 限速。"""

    name = "BehaviorAgent"

    def __init__(self, behavior="normal", perception="ground_truth",
                 target_speed_kph=None, ignore_speed_limit=False):
        self.behavior = behavior
        self.perception = perception
        self.target_speed_kph = target_speed_kph
        self.ignore_speed_limit = bool(ignore_speed_limit)
        self._agent = None

    # -- 溯源 --------------------------------------------------------------
    def _is_default(self):
        return self.target_speed_kph is None and not self.ignore_speed_limit

    def spec(self):
        if self._is_default():
            return policy_spec(self.behavior, self.perception)
        base = policy_spec(self.behavior, self.perception)
        extra = LOS_TAG if self.perception == "los_occluded" else b""
        merged = _agents_digest(extra) + _sut_self_digest()
        extended = {
            "name": self.name,
            "behavior": self.behavior,
            "perception": self.perception,
            "source_sha256": hashlib.sha256(merged.encode()).hexdigest(),
            "configuration": "official_defaults_%s_speed_override" % self.behavior,
            "observation": base["observation"],
            "target_speed_kph": self.target_speed_kph,
            "ignore_speed_limit": self.ignore_speed_limit,
            "sut_source_sha256": _sut_self_digest(),
        }
        return extended

    # -- 生命周期 ----------------------------------------------------------
    def _desired_limit_kph(self):
        if self.target_speed_kph is not None:
            return float(self.target_speed_kph)
        if self.ignore_speed_limit:
            return 120.0
        return None

    def reset(self, ego, world, carla_map, plan, case):
        from agents.navigation.behavior_agent import BehaviorAgent
        agent = BehaviorAgent(ego, behavior=self.behavior, opt_dict={}, map_inst=carla_map)

        if self.perception == "los_occluded":
            original = agent._vehicle_obstacle_detected

            def _filtered(vehicle_list=None, *args, **kwargs):
                if vehicle_list is not None:
                    tf = ego.get_transform()
                    fwd = tf.get_forward_vector()
                    vehicle_list = filter_occluded_vehicles(
                        tf.location, (fwd.x, fwd.y), list(vehicle_list))
                return original(vehicle_list, *args, **kwargs)

            agent._vehicle_obstacle_detected = _filtered

        desired = self._desired_limit_kph()
        if desired is not None:
            # BehaviorAgent 每帧在 _update_information() 里把 _speed_limit 重置为地图限速，
            # 且巡航速度取 min(max_speed, _speed_limit - speed_lim_dist)。
            # 因此必须同时抬高 max_speed、清零速度调距，并在更新后覆写 _speed_limit。
            agent._behavior.max_speed = max(float(agent._behavior.max_speed), desired)
            agent._behavior.speed_lim_dist = 0.0
            original_update = agent._update_information

            def _update():
                original_update()
                agent._speed_limit = desired
                agent._local_planner.set_speed(desired)
                agent._look_ahead_steps = int(desired / 10)

            agent._update_information = _update

        if plan:
            agent.set_global_plan(plan)
        self._agent = agent

    def step(self, t, ego, world, actors_by_id):
        return self._agent.run_step()

    def done(self):
        return bool(self._agent.done())


class SpeedingBehaviorSUT(CarlaBehaviorSUT):
    """允许突破 OpenDRIVE 限速的 SUT——用于实测填充 `self_induced_unavoidable` 缺陷类。"""

    name = "SpeedingBehaviorAgent"

    def __init__(self, target_speed_kph=90.0, behavior="aggressive",
                 perception="ground_truth"):
        super().__init__(behavior=behavior, perception=perception,
                         target_speed_kph=target_speed_kph, ignore_speed_limit=True)


class LatAwareBehaviorSUT(CarlaBehaviorSUT):
    """在 `BehaviorAgent` 输出上叠加一层纯几何横向切入预警制动（闭环修复层）。"""

    name = "LatAwareBehaviorAgent"

    def __init__(self, behavior="normal", perception="ground_truth",
                 lat_dist_trigger_m=4.2, lat_vel_trigger_mps=0.35,
                 long_window_m=(0.0, 22.0), brake_level=0.85,
                 target_speed_kph=None, ignore_speed_limit=False):
        super().__init__(behavior=behavior, perception=perception,
                         target_speed_kph=target_speed_kph,
                         ignore_speed_limit=ignore_speed_limit)
        self.lat_dist_trigger_m = float(lat_dist_trigger_m)
        self.lat_vel_trigger_mps = float(lat_vel_trigger_mps)
        self.long_window_m = tuple(long_window_m)
        self.brake_level = float(brake_level)
        self.last_intervention = None

    def spec(self):
        base = policy_spec(self.behavior, self.perception)
        extra = LOS_TAG if self.perception == "los_occluded" else b""
        merged = _agents_digest(extra) + _sut_self_digest()
        return {
            "name": self.name,
            "behavior": self.behavior,
            "perception": self.perception,
            "source_sha256": hashlib.sha256(merged.encode()).hexdigest(),
            "configuration": "lat_aware_%s" % self.behavior,
            "observation": base["observation"],
            "lat_dist_trigger_m": self.lat_dist_trigger_m,
            "lat_vel_trigger_mps": self.lat_vel_trigger_mps,
            "long_window_m": list(self.long_window_m),
            "brake_level": self.brake_level,
            "sut_source_sha256": _sut_self_digest(),
        }

    def step(self, t, ego, world, actors_by_id):
        control = self._agent.run_step()
        ego_id = ego.id
        tf = ego.get_transform()
        fwd = tf.get_forward_vector()
        self.last_intervention = None
        for aid, actor in (actors_by_id or {}).items():
            if actor is ego or getattr(actor, "id", None) == ego_id:
                continue
            if "walker" in actor.type_id:
                continue
            if detect_lateral_intrusion(
                    tf.location, (fwd.x, fwd.y),
                    actor.get_location(), actor.get_velocity(),
                    lat_dist_trigger_m=self.lat_dist_trigger_m,
                    lat_vel_trigger_mps=self.lat_vel_trigger_mps,
                    long_window_m=self.long_window_m):
                self.last_intervention = aid
                control.throttle = 0.0
                control.brake = max(float(control.brake), self.brake_level)
                break
        return control


class CallableSUT(SUTAdapter):
    """通用回调适配器：供单测 mock 与外部/学习型规划器接入。"""

    def __init__(self, name, step_fn, done_fn=None, reset_fn=None, config=None):
        if not callable(step_fn):
            raise ValueError("step_fn 必须可调用")
        self.name = name
        self._step_fn = step_fn
        self._done_fn = done_fn
        self._reset_fn = reset_fn
        self.config = dict(config or {})

    def spec(self):
        payload = repr(sorted(self.config.items())).encode()
        return {
            "name": self.name,
            "source_sha256": hashlib.sha256(payload + _sut_self_digest().encode()).hexdigest(),
            "configuration": "callable",
            "config": dict(self.config),
        }

    def reset(self, ego, world, carla_map, plan, case):
        if self._reset_fn is not None:
            self._reset_fn(ego=ego, world=world, carla_map=carla_map, plan=plan, case=case)

    def step(self, t, ego, world, actors_by_id):
        return self._step_fn(t=t, ego=ego, world=world, actors_by_id=actors_by_id)

    def done(self):
        return bool(self._done_fn()) if self._done_fn is not None else False


# --------------------------------------------------------------------------- #
# 注册表与工厂
# --------------------------------------------------------------------------- #
SUT_REGISTRY = {
    "BehaviorAgent": CarlaBehaviorSUT,
    "SpeedingBehaviorAgent": SpeedingBehaviorSUT,
    "LatAwareBehaviorAgent": LatAwareBehaviorSUT,
}
# `validate_case` 接受的自车策略名（含回调适配器）
SUT_NAMES = tuple(SUT_REGISTRY) + ("CallableSUT",)


def make_sut(name="BehaviorAgent", **kwargs):
    cls = SUT_REGISTRY.get(name)
    if cls is None:
        raise ValueError("未注册的 SUT: %r（可选：%s）" % (name, ", ".join(SUT_REGISTRY)))
    return cls(**kwargs)


def sut_from_policy(policy):
    """从 case 里记录的 `policy` 字典重建适配器（往返一致）。"""
    p = dict(policy or {})
    name = p.get("name") or "BehaviorAgent"
    behavior = p.get("behavior", "normal")
    perception = p.get("perception", "ground_truth")
    if name == "BehaviorAgent":
        return CarlaBehaviorSUT(
            behavior=behavior, perception=perception,
            target_speed_kph=p.get("target_speed_kph"),
            ignore_speed_limit=bool(p.get("ignore_speed_limit", False)))
    if name == "SpeedingBehaviorAgent":
        return SpeedingBehaviorSUT(
            target_speed_kph=p.get("target_speed_kph", 90.0),
            behavior=behavior, perception=perception)
    if name == "LatAwareBehaviorAgent":
        return LatAwareBehaviorSUT(
            behavior=behavior, perception=perception,
            lat_dist_trigger_m=p.get("lat_dist_trigger_m", 4.2),
            lat_vel_trigger_mps=p.get("lat_vel_trigger_mps", 0.35),
            long_window_m=tuple(p.get("long_window_m") or (0.0, 22.0)),
            brake_level=p.get("brake_level", 0.85),
            target_speed_kph=p.get("target_speed_kph"),
            ignore_speed_limit=bool(p.get("ignore_speed_limit", False)))
    raise ValueError("无法从策略字典重建 SUT: %r（CallableSUT 需显式传入 sut=）" % name)
