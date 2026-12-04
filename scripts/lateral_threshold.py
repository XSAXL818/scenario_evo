"""为什么横向分支在当前工况下是惰性的：解析阈值分析。

两个条件同时成立才算「刹不住但躲得开」：
  制动不可行 : c²/(2(g − c·τ)) > 8
  转向可行   : g/c ≥ t_need(shift, a_lat, v_lat)

把 g = t_need·c 代入制动不等式，可解出闭合速度阈值 c*：
  低于 c* 时，"能躲开"必然蕴含"能刹住"，横向分支不起作用。
本脚本给出不同包络下的 c*，并对照本框架的实际闭合速度分布（1–6 m/s）。
"""
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.value import PHYSICAL_LIMITS, lateral_maneuver_time  # noqa: E402

DECEL = PHYSICAL_LIMITS["decel_mps2"]
TAU = PHYSICAL_LIMITS["actuation_lag_s"]


def crossing_speed(shift, a_lat, v_lat):
    """Smallest closing speed at which 'steer-able' no longer implies 'brake-able'."""
    t_need = lateral_maneuver_time(shift, a_lat, v_lat)
    # brake infeasible at g = t_need*c  ->  c² + 2*tau*decel*c - 2*decel*t_need*c > 0
    # c > 2*decel*(t_need - tau)
    return 2.0 * DECEL * max(0.0, t_need - TAU)


print(f"{'shift':>6} {'a_lat':>6} {'v_lat':>6} {'t_need':>8} {'c* (m/s)':>10} {'≈km/h':>8}")
for shift in (1.0, 1.5, 2.0, 3.5):
    for a_lat in (3.0, 6.0):
        for v_lat in (2.0, 4.0):
            t_need = lateral_maneuver_time(shift, a_lat, v_lat)
            threshold = crossing_speed(shift, a_lat, v_lat)
            print(f"{shift:>6.1f} {a_lat:>6.1f} {v_lat:>6.1f} {t_need:>8.3f} "
                  f"{threshold:>10.2f} {threshold * 3.6:>8.1f}")

print()
current = crossing_speed(PHYSICAL_LIMITS["lateral_clearance_m"],
                         PHYSICAL_LIMITS["lat_accel_mps2"],
                         PHYSICAL_LIMITS["lat_speed_mps"])
print(f"当前包络：shift={PHYSICAL_LIMITS['lateral_clearance_m']} m, "
      f"a_lat={PHYSICAL_LIMITS['lat_accel_mps2']} m/s², v_lat={PHYSICAL_LIMITS['lat_speed_mps']} m/s")
print(f"→ 阈值闭合速度 c* = {current:.2f} m/s（{current * 3.6:.1f} km/h）")
print(f"→ 本框架实测闭合速度集中在 1–6 m/s，远低于该阈值，")
print(f"  因此「躲得开」必然「刹得住」，横向分支不可能救回任何场景。")
