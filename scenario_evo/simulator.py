"""确定性一维运动学示例；只验证工程闭环，不代表 CARLA 或真实 ADS。"""
import time
from .domain import Outcome


class ToySimulator:
    name = "toy_1d"

    def run(self, scenario):
        scenario.validate()
        started = time.perf_counter()
        ego_x, lead_x = 0.0, scenario.gap
        ego_v = lead_v = scenario.speed
        rows, min_gap, min_ttc, hit_time = [], scenario.gap, None, None
        for step in range(round(scenario.horizon / scenario.dt) + 1):
            t = step * scenario.dt
            gap = lead_x - ego_x  # x 表示相邻车身边缘，gap 是保险杠间距。
            closing = ego_v - lead_v
            ttc = gap / closing if closing > 1e-8 and gap > 0 else None
            min_gap = min(min_gap, gap)
            if ttc is not None:
                min_ttc = ttc if min_ttc is None else min(min_ttc, ttc)
            rows.append({"time_s": round(t, 4), "gap_m": round(gap, 5),
                         "ego_speed_mps": round(ego_v, 5), "lead_speed_mps": round(lead_v, 5)})
            if gap <= 0:
                hit_time = t
                break
            if step == round(scenario.horizon / scenario.dt):
                break
            lead_a = scenario.lead_decel if scenario.lead_brakes and t >= scenario.lead_brake_at else 0
            ego_a = scenario.ego_decel if scenario.lead_brakes and t >= scenario.lead_brake_at + scenario.ego_reaction else 0
            # 区间内积分到停车时刻，避免负速度或停车后位置倒退。
            def advance(x, v, decel):
                move_t = min(scenario.dt, v / decel) if decel else scenario.dt
                return x + v * move_t - 0.5 * decel * move_t ** 2, max(0, v - decel * scenario.dt)
            ego_x, ego_v = advance(ego_x, ego_v, ego_a)
            lead_x, lead_v = advance(lead_x, lead_v, lead_a)
        return Outcome(self.name, hit_time is not None, hit_time, round(min_gap, 5),
                       min_ttc, True, time.perf_counter() - started, rows,
                       {"controller": "scripted_delayed_braking", "seed": "deterministic",
                        "limitation": "一维制动模型，不包含感知、转向、轮胎和车辆动力学"})
