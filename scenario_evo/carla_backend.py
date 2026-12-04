"""CARLA 直线双车适配器。需独占空测试世界，允许直行穿过空路口。"""
import math
import os
import time
from .domain import Outcome


def connect():
    import sys
    import time
    from pathlib import Path
    import importlib.util
    api_dir = os.environ.get("CARLA_PYTHON_API_DIR")
    if api_dir and "carla" not in sys.modules:
        sys.path.insert(0, str(Path(api_dir).resolve()))
    carla_module = sys.modules.get("carla")
    if carla_module is None:
        local_module = Path(__file__).resolve().parents[1] / "vendor/carla_1_0/carla.cp310-win_amd64.pyd"
        spec = importlib.util.spec_from_file_location("carla", local_module)
        if spec is None or spec.loader is None:
            raise ImportError("无法装载项目内 CARLA Python 客户端")
        carla_module = importlib.util.module_from_spec(spec)
        sys.modules["carla"] = carla_module
        spec.loader.exec_module(carla_module)
    carla = carla_module
    client = carla.Client(os.environ.get("CARLA_HOST", "127.0.0.1"),
                          int(os.environ.get("CARLA_PORT", "2000")))
    client.set_timeout(float(os.environ.get("CARLA_TIMEOUT", "5")))
    # 新启动服务器可能先开放 TCP，随后才完成 world/RPC 初始化。
    retry_until = time.monotonic() + float(os.environ.get("CARLA_STARTUP_TIMEOUT", "30"))
    while True:
        try:
            client.get_server_version()
            break
        except RuntimeError:
            if time.monotonic() >= retry_until:
                raise RuntimeError("CARLA RPC 未在启动等待时间内就绪") from None
            time.sleep(0.5)
    return client


class CarlaSimulator:
    name = "carla"

    def __init__(self):
        self.client = connect()

    def run(self, scenario):
        import carla
        scenario.validate()
        started = time.perf_counter()
        world = self.client.get_world()
        previous = world.get_settings()
        if previous.synchronous_mode:
            raise RuntimeError("当前世界已被设为同步模式，可能存在其他 tick 客户端；请使用独立测试世界")
        if world.get_actors().filter("vehicle.*") or world.get_actors().filter("walker.pedestrian.*"):
            raise RuntimeError("当前世界存在车辆或行人。请准备独立空测试世界；脚本不会删除已有演员")
        # 不切换地图、不控制 Traffic Manager、不触发任何引擎构建。
        selected = None
        for origin in world.get_map().generate_waypoints(5.0):
            if origin is None or origin.is_junction:
                continue
            track, current = [origin], origin
            for _ in range(180):
                choices = current.next(1.0)
                if not choices:
                    break
                # 独立空世界允许直行穿越路口；选择最接近原始朝向的分支。
                current = min(choices, key=lambda wp: abs(
                    (wp.transform.rotation.yaw - origin.transform.rotation.yaw + 180) % 360 - 180))
                yaw = (current.transform.rotation.yaw - origin.transform.rotation.yaw + 180) % 360 - 180
                offset = current.transform.location - origin.transform.location
                forward = origin.transform.get_forward_vector()
                lateral = abs(offset.x * forward.y - offset.y * forward.x)
                if abs(yaw) > 2 or lateral > 0.35:
                    break
                track.append(current)
            # 覆盖初始间距和主车停车距离，留出余量。
            needed = scenario.gap + 8 + scenario.speed * (scenario.lead_brake_at + scenario.ego_reaction) + scenario.speed ** 2 / (2 * scenario.ego_decel) + 15
            if len(track) > needed:
                selected = track
                break
        if selected is None:
            raise RuntimeError("当前地图未找到足够长的无路口直道；请手动准备含长直道的地图")
        actors, sensor, collisions = [], None, []
        changed = False
        try:
            settings = world.get_settings()
            settings.synchronous_mode = True
            settings.fixed_delta_seconds = scenario.dt
            world.apply_settings(settings)
            changed = True
            blueprints = sorted(world.get_blueprint_library().filter("vehicle.tesla.model3"), key=lambda b: b.id)
            if not blueprints:
                raise RuntimeError("未找到 vehicle.tesla.model3；请检查 CARLA 内容资源")
            blueprint = blueprints[0]
            if blueprint.has_attribute("role_name"):
                blueprint.set_attribute("role_name", "scenario_evo_test")
            for index in (0, round(scenario.gap + 5)):
                wp = selected[index]
                transform = wp.transform
                transform.location.z += 0.5
                actor = world.try_spawn_actor(blueprint, transform)
                if actor is None:
                    raise RuntimeError("测试车辆生成失败")
                actors.append(actor)
            ego, lead = actors
            # 按实际车身长度设置保险杠间距，两个分支使用同一出生位置。
            length_sum = ego.bounding_box.extent.x + lead.bounding_box.extent.x
            forward = selected[0].transform.get_forward_vector()
            lead_transform = lead.get_transform()
            ego_location = ego.get_location()
            ahead = selected[0].next(scenario.gap + length_sum)[0].transform
            lead_transform.location = ahead.location
            lead_transform.location.z += 0.5
            lead_transform.rotation = selected[0].transform.rotation
            lead.set_transform(lead_transform)
            for _ in range(20):
                for actor in actors:
                    actor.apply_control(carla.VehicleControl(brake=1.0))
                world.tick()
            sensor = world.spawn_actor(world.get_blueprint_library().find("sensor.other.collision"),
                                       carla.Transform(), attach_to=ego)
            sensor.listen(lambda event: collisions.append({"frame": event.frame,
                "timestamp": event.timestamp, "other_type": event.other_actor.type_id}))
            velocity = carla.Vector3D(forward.x * scenario.speed, forward.y * scenario.speed, 0)
            for _ in range(5):
                commands = []
                for actor in actors:
                    commands.extend([carla.command.ApplyVehicleControl(actor.id, carla.VehicleControl(throttle=0.2)),
                                     carla.command.ApplyTargetVelocity(actor.id, velocity)])
                responses = self.client.apply_batch_sync(commands, True)
                if any(response.error for response in responses):
                    raise RuntimeError("双车初始速度批量设置失败")
            # 固定观察窗口覆盖原场景制动完成及一秒余量；两个干预共用同一窗口。
            # 使用 schema 允许的最大延迟 2 秒，三个分支观察窗完全一致。
            observation = min(scenario.horizon, scenario.lead_brake_at + 2.0
                              + scenario.speed / min(scenario.ego_decel, scenario.lead_decel) + 1.0)
            start_time = world.get_snapshot().timestamp.elapsed_seconds
            trace, min_gap, min_ttc, hit_time = [], float("inf"), None, None
            initial_ok = True
            for step in range(round(observation / scenario.dt) + 1):
                t = step * scenario.dt
                e, l = ego.get_location(), lead.get_location()
                gap = (l.x - e.x) * forward.x + (l.y - e.y) * forward.y - length_sum
                speeds = []
                for actor in actors:
                    v = actor.get_velocity()
                    speeds.append(math.sqrt(v.x * v.x + v.y * v.y))
                closing = speeds[0] - speeds[1]
                min_gap = min(min_gap, gap)
                if closing > 1e-6 and gap > 0:
                    ttc = gap / closing
                    min_ttc = ttc if min_ttc is None else min(ttc, min_ttc)
                trace.append({"time_s": t, "gap_m": gap,
                              "ego_speed_mps": speeds[0], "lead_speed_mps": speeds[1],
                              "ego_brake": ego.get_control().brake, "lead_brake": lead.get_control().brake,
                              "ego_throttle": ego.get_control().throttle, "lead_throttle": lead.get_control().throttle})
                trace[-1].update({"ego_yaw": ego.get_transform().rotation.yaw,
                    "lead_yaw": lead.get_transform().rotation.yaw,
                    "ego_gear": ego.get_control().gear, "lead_gear": lead.get_control().gear})
                if step == 0:
                    initial_ok = abs(gap - scenario.gap) <= 1.0 and all(abs(v - scenario.speed) <= 1.0 for v in speeds)
                if collisions:
                    hit_time = max(0, collisions[0]["timestamp"] - start_time)
                    break
                if step == round(observation / scenario.dt):
                    break
                for actor, speed, trigger, decel in [
                    (lead, speeds[1], scenario.lead_brake_at, scenario.lead_decel),
                    (ego, speeds[0], scenario.lead_brake_at + scenario.ego_reaction, scenario.ego_decel)]:
                    braking = scenario.lead_brakes and t >= trigger
                    # decel 在 CARLA 中映射为制动踏板，不等于实测减速度；轨迹记录实际速度。
                    control = carla.VehicleControl(brake=min(1.0, decel / 8.0)) if braking else carla.VehicleControl(
                        throttle=max(0.0, min(0.6, 0.15 + 0.2 * (scenario.speed - speed))))
                    actor.apply_control(control)
                world.tick()
            # 排空少量传感器到达延迟；不把几何重叠自动当成碰撞传感器事件。
            for _ in range(3):
                for actor in actors:
                    actor.apply_control(carla.VehicleControl(brake=1.0))
                world.tick()
            events = [event for event in collisions if 0 <= event["timestamp"] - start_time <= scenario.horizon]
            hit_time = max(0, events[0]["timestamp"] - start_time) if events else None
            return Outcome(self.name, bool(events), hit_time, min_gap, min_ttc,
                initial_ok and not (min_gap <= 0 and not events), time.perf_counter() - started, trace,
                {"map": world.get_map().name, "server_version": self.client.get_server_version(),
                 "client_version": self.client.get_client_version(), "collision_events": events,
                 "initial_conditions_valid": initial_ok, "observation_window_s": observation,
                 "controller": "scripted_delayed_braking_pedal", "seed": "no_random_traffic",
                 "limitation": "脚本制动控制器；踏板强度非标定减速度；尚非真实 ADS 基准"})
        finally:
            try:
                if sensor is not None:
                    sensor.stop()
                    sensor.destroy()
            finally:
                try:
                    for actor in reversed(actors):
                        if actor.is_alive:
                            actor.destroy()
                finally:
                    if changed:
                        world.apply_settings(previous)
