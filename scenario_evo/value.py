"""场景价值判据：合格策略可解 ∧ 当前主车失败。

这是本项目从"指标批评"转向"生成有价值测试场景"后的核心定义。它不是任意约定，
而是把两件事同时变成可计算的：

1. **失败**：当前主车发生了碰撞 / 卡死 / 规则违反（由运行时事件判定，不用代理指标）。
2. **可解**：存在一个合格策略能通过。本模块把"合格策略"定义为**完美驾驶员**——
   反应延迟 0、在物理附着极限内制动、必要时转向。若连完美驾驶员都过不去，
   该场景只是一次物理定律的演示，测不出任何算法缺陷，因此**没有测试价值**。

**为什么"突发插入"也算有价值场景**：合格驾驶员的定义里包含"预判"，而预判的前提是
背景车的机动在物理上是可观测的——打灯 / 开始横向位移。因此判定可解性的时刻是
**对手机动开始的瞬间**，而不是碰撞前一帧。主车的缺陷往往正是反应慢、跟车距离小、
对横向侵入不敏感；这类缺陷只有在"从机动开始就算、完美驾驶员能过"的口径下才被暴露，
而不是在"从碰撞前 0.2 s 算、谁都过不去"的口径下被掩盖。
"""
import math

# CARLA 车辆在干沥青上的典型能力包络；判定用的保守值，可在报告里覆盖。
PHYSICAL_LIMITS = {
    "decel_mps2": 8.0,           # 紧急制动
    "accel_mps2": 4.0,           # 常见起步加速
    "lat_accel_mps2": 3.0,       # 横向不甩尾
    # 执行滞后：制动不是瞬时建立的，这段时间仍在消耗净空。忽略它会系统性低估所需减速度，
    # 使"差一点刹不住"的场景被误判为可解。
    "actuation_lag_s": 0.2,
    # 横向回避的包络与所需位移：ego 半宽 0.9 + 对手半宽 0.9 + 0.2 余量。
    # 走廊宽度是常量近似，不是真实车道几何——这一条必须写进报告的 limitations。
    "lat_speed_mps": 2.0,
    "lateral_clearance_m": 2.0,
    # 合规参考状态（用于识别主车自致不可避）：默认城市路段限速与最小安全跟车时距。
    "admissible_speed_limit_mps": 7.5,
    "admissible_min_headway_s": 1.0,
}

CRITERION_VERSION = "scenario-value-v2.0"

VALUE_SPEC = {
    "schema": "scenario-value-v1",
    "valuable": "ego_failed and reference_solvable and physically_consistent",
    "reference_policy": "反应延迟 0、在 decel_mps2 内制动、必要时转向（lat_accel_mps2 内）",
    "judgement_instant": "对手机动开始（可用 ego 与对手状态）",
    "note": "不可解的场景是无效测试；物理不自洽的场景是无效生成。",
}


def braking_distance(speed_mps, decel_mps2):
    """Stopping distance from `speed_mps` at a constant `decel_mps2`."""
    if speed_mps <= 0 or decel_mps2 <= 0:
        return 0.0
    return speed_mps * speed_mps / (2.0 * decel_mps2)


def required_decel_to_stop(speed_mps, gap_m):
    """Constant deceleration needed to stop exactly within `gap_m`.

    This is the number that decides whether a perfect driver could have avoided the contact
    when the opponent's manoeuvre began.
    """
    if gap_m <= 0:
        return math.inf
    return speed_mps * speed_mps / (2.0 * gap_m)


def closing_speed(ego_speed_mps, opponent_speed_mps=None):
    """Speed at which the gap is being consumed.

    A hazard that is itself moving away needs less braking than a stationary one; ignoring that
    overstates the demand for every cut-in and every lead-brake, where the opponent is rolling.
    """
    if opponent_speed_mps is None:
        return max(0.0, float(ego_speed_mps))
    return max(0.0, float(ego_speed_mps) - float(opponent_speed_mps))


def effective_gap(gap_m, closing_mps, limits=None):
    """Free space actually available for braking, after the actuation lag eats into it."""
    lag = (limits or PHYSICAL_LIMITS).get("actuation_lag_s", 0.0)
    return float(gap_m) - max(0.0, float(closing_mps)) * float(lag)


def projected_closing_speed(trace, index, dt, actor_id=None):
    """Rate at which the gap shrinks, along the ego's heading.

    Taken from the recorded longitudinal separation between the two actors rather than from the
    opponent's speed magnitude: a pedestrian crossing laterally at 1.4 m/s is not "leaving" the
    ego's path, yet subtracting its speed magnitude pretends it is, and the demand gets discounted.
    Supports both single-actor traces (`npc_longitudinal_m`) and multi-actor traces (`actors[aid]`).
    """
    if not isinstance(index, int) or index < 1 or index >= len(trace):
        return None
    if not dt or dt <= 0:
        return None
    if actor_id is not None:
        curr_act = (trace[index].get("actors") or {}).get(actor_id) or {}
        prev_act = (trace[index - 1].get("actors") or {}).get(actor_id) or {}
        current = curr_act.get("longitudinal_m")
        previous = prev_act.get("longitudinal_m")
    else:
        current = trace[index].get("npc_longitudinal_m")
        previous = trace[index - 1].get("npc_longitudinal_m")
    if not isinstance(current, (int, float)) or not isinstance(previous, (int, float)):
        return None
    return max(0.0, (previous - current) / dt)


def lateral_maneuver_time(shift_m, lat_accel_mps2, lat_speed_mps):
    """Minimum time for a rest-to-rest lateral shift under acceleration and speed limits.

    Acceleration-limited: t = 2*sqrt(dy/a) (peak lateral speed = a*t/2).
    If that peak exceeds the lateral speed limit, cruise instead: t = dy/vmax + vmax/a.
    """
    if shift_m <= 0:
        return 0.0
    a = max(1e-6, float(lat_accel_mps2))
    vmax = max(1e-6, float(lat_speed_mps))
    t_accel = 2.0 * math.sqrt(shift_m / a)
    if a * t_accel / 2.0 <= vmax + 1e-9:
        return t_accel
    return shift_m / vmax + vmax / a


def lateral_escape(gap_m, closing_mps, limits=None, shift_m=None):
    """Can the ego steer out of the hazard corridor before contact?"""
    limit = limits or PHYSICAL_LIMITS
    shift = limit.get("lateral_clearance_m", 2.0) if shift_m is None else float(shift_m)
    need = lateral_maneuver_time(shift, limit["lat_accel_mps2"], limit["lat_speed_mps"])
    if closing_mps <= 0:
        return {"feasible": True, "time_needed_s": round(need, 3),
                "time_available_s": None, "shift_m": shift}
    available = float(gap_m) / float(closing_mps)
    return {"feasible": need <= available + 1e-9,
            "time_needed_s": round(need, 3),
            "time_available_s": round(available, 3),
            "shift_m": shift}


def solvability(ego_speed_mps, gap_m, closing_mps, limits=None, shift_m=None):
    """Two ways to avoid contact: brake to zero closing speed, or steer out of the corridor.

    Reporting both matters: the braking branch alone cannot declare a scenario unavoidable,
    because "no braking solution" does not imply "no solution".
    """
    limit = limits or PHYSICAL_LIMITS
    required_brake = required_decel_to_avoid(ego_speed_mps, gap_m, None, limits, closing_mps)
    brake_ok = required_brake <= limit["decel_mps2"] + 1e-9
    steer = lateral_escape(gap_m, closing_mps, limits, shift_m)
    verdict = ("both" if brake_ok and steer["feasible"] else
               "brake" if brake_ok else
               "steer" if steer["feasible"] else "none")
    return {"solvable": verdict != "none", "solved_by": verdict,
            "brake": {"required_decel_mps2": (None if math.isinf(required_brake)
                                              else round(required_brake, 3)),
                      "limit_mps2": limit["decel_mps2"], "feasible": brake_ok},
            "steer": steer}


def required_decel_to_avoid(ego_speed_mps, gap_m, opponent_speed_mps=None, limits=None,
                            closing_override=None):
    """Constant deceleration needed to null the closing speed within the usable gap."""
    closing = (closing_speed(ego_speed_mps, opponent_speed_mps)
               if closing_override is None else max(0.0, float(closing_override)))
    usable = effective_gap(gap_m, closing, limits)
    if usable <= 0:
        return math.inf
    return closing * closing / (2.0 * usable)


def reference_solvable(ego_speed_mps, gap_m, limits=None, opponent_speed_mps=None,
                       closing_override=None):
    """Could a zero-reaction-delay driver braking at the physical limit avoid contact?

    `gap_m` is the free distance to the hazard at the judgement instant, `ego_speed_mps` the
    speed then. `closing_override` lets the caller supply a projected closing speed measured from
    the recorded trajectory, which is the honest quantity when the opponent moves sideways.
    Returns (solvable, required_decel, limit_decel).
    """
    limit = (limits or PHYSICAL_LIMITS)["decel_mps2"]
    required = required_decel_to_avoid(ego_speed_mps, gap_m, opponent_speed_mps, limits,
                                       closing_override)
    closing = (closing_speed(ego_speed_mps, opponent_speed_mps)
               if closing_override is None else max(0.0, float(closing_override)))
    # Braking is one option, not the definition of avoidability: a scenario where braking is
    # infeasible but steering out of the corridor is feasible is still avoidable.
    steer_ok = lateral_escape(gap_m, closing, limits)["feasible"]
    return (required <= limit + 1e-9) or steer_ok, required, limit


def physically_consistent(opponent_lat_accel_mps2=None, opponent_decel_mps2=None, limits=None):
    """Reject scenarios that only exist because an actor exceeded its own envelope.

    A background car that brakes at 30 m/s^2 or swerves sideways instantly is not a test case,
    it is a physics violation, and any failure it causes is meaningless.
    """
    limit = limits or PHYSICAL_LIMITS
    if opponent_lat_accel_mps2 is not None and abs(opponent_lat_accel_mps2) > limit["lat_accel_mps2"] + 1e-9:
        return False, f"对手横向加速度 {opponent_lat_accel_mps2:.2f} 超出 {limit['lat_accel_mps2']}"
    if opponent_decel_mps2 is not None and abs(opponent_decel_mps2) > limit["decel_mps2"] + 1e-9:
        return False, f"对手减速度 {opponent_decel_mps2:.2f} 超出 {limit['decel_mps2']}"
    return True, None


def classify(ego_failed, solvable, consistent=True, inconsistent_reason=None):
    """Map the three booleans onto a verdict the generator can optimise for."""
    if not consistent:
        return "invalid_unphysical", inconsistent_reason
    if not ego_failed:
        return "not_a_failure", "主车未失败，场景无信息量"
    if not solvable:
        return "invalid_unavoidable", "连完美驾驶员也过不去，测不出算法缺陷"
    return "valuable", None


def evaluate(ego_failed, ego_speed_mps, gap_m, opponent_lat_accel_mps2=None,
             opponent_decel_mps2=None, limits=None, opponent_speed_mps=None,
             closing_override=None):
    """One call that returns everything a report needs."""
    solvable, required, limit = reference_solvable(
        ego_speed_mps, gap_m, limits, opponent_speed_mps, closing_override)
    consistent, reason = physically_consistent(opponent_lat_accel_mps2, opponent_decel_mps2, limits)
    verdict, why = classify(ego_failed, solvable, consistent, reason)
    return {
        "schema": "scenario-value-v1",
        "verdict": verdict,
        "why": why,
        "ego_failed": bool(ego_failed),
        "reference_solvable": bool(solvable),
        "physically_consistent": bool(consistent),
        "gap_m": round(gap_m, 3),
        "ego_speed_mps": round(ego_speed_mps, 3),
        "required_decel_mps2": None if math.isinf(required) else round(required, 3),
        "decel_limit_mps2": limit,
        "headroom": None if math.isinf(required) else round(limit - required, 3),
    }


def headway_s(gap_m, ego_speed_mps, opponent_speed_mps=0.0):
    """Time to contact if nothing changes; reported so a scenario is readable at a glance."""
    closing = ego_speed_mps - opponent_speed_mps
    if closing <= 1e-6:
        return None
    return round(gap_m / closing, 3)


# --- 事件驱动的失败判定（不使用任何代理指标） -------------------------------------
STUCK_MIN_PROGRESS_M = 1.0


def failure_from_events(result):
    """Judge ego failure from runtime events only.

    Returns (failed, reasons). Deliberately ignores `failure_evaluation.severity`, RSS margins,
    TTC and jerk: those are the proxy metrics this project established cannot carry difficulty,
    and the objective requires failure to come from observable events.
    """
    reasons = []
    events = result.get("collision_events") or []
    involved = [event for event in events
                if event.get("other_role_id") in (None, "ego")
                or event.get("ego_involved") is True]
    if result.get("ego_collision") or involved:
        reasons.append("collision")

    rule = result.get("rule") or {}
    if rule.get("crossed_while_red"):
        reasons.append("red_light_violation")

    # A car that simply does not move is not a failed test: stagnation is a validity signal
    # (criteria.stagnation says so explicitly), and treating it as failure manufactures defects
    # out of correct yielding behaviour.
    return bool(reasons), reasons


def _select_multi_onset_and_actor(full_trace, result, case):
    """For multi-actor v2 traces, identify the dynamic trigger frame and the hazard actor.

    - In `cutout_reveal`, `obstacle_holds` starts at t=0, while the real hazard onset is when
      `occluder_evades` triggers and exposes the stationary `obstacle`.
    - In `brake_then_merge` and lateral v2 families, `merge` / `evade` is the primary lateral
      hazard event when triggered; otherwise fall back to dependent (`after`) events.
    - For general multi-actor collisions, the hazard actor is the `other_role_id` recorded by
      the ego collision sensor (or the dynamic event actor / closest forward actor at onset).
    """
    events = (case or {}).get("events") or []
    lateral_eids = [e["id"] for e in events
                    if (e.get("action") or {}).get("type") in ("merge", "evade")]
    dependent_eids = [e["id"] for e in events
                      if (e.get("trigger") or {}).get("after") is not None]
    onset_index = None
    triggered_eid = None
    for candidate_group in (lateral_eids, dependent_eids):
        if not candidate_group:
            continue
        for idx, row in enumerate(full_trace):
            started = row.get("started_events") or {}
            hit = next((eid for eid in candidate_group if eid in started), None)
            if hit is not None:
                onset_index = idx
                triggered_eid = hit
                break
        if onset_index is not None:
            break
    if onset_index is None:
        onset_index = next((index for index, row in enumerate(full_trace)
                            if row.get("event_triggered")), None)
    if onset_index is None:
        return None, None
    onset_row = full_trace[onset_index]
    actors_map = onset_row.get("actors")
    if not isinstance(actors_map, dict) or not actors_map:
        return onset_index, None

    coll_events = result.get("collision_events") or []
    hazard_actor = next((ev.get("other_role_id") for ev in coll_events
                         if ev.get("other_role_id") in actors_map), None)
    family = ((case or {}).get("recipe") or {}).get("family")
    if hazard_actor is None and family == "cutout_reveal" and "obstacle" in actors_map:
        hazard_actor = "obstacle"
    if hazard_actor is None and triggered_eid is not None:
        ev_actor = next((e.get("actor") for e in events if e.get("id") == triggered_eid), None)
        if ev_actor in actors_map:
            hazard_actor = ev_actor
    if hazard_actor is None:
        hazard_actor = min(
            actors_map.keys(),
            key=lambda aid: float((actors_map[aid] or {}).get("clearance_proxy_m", float("inf"))),
        )
    return onset_index, hazard_actor


def evaluate_result(result, case=None):
    """One value verdict for a finished run, from events plus kinematics only."""
    full_trace = result.get("trace") or []
    onset_index, hazard_actor = _select_multi_onset_and_actor(full_trace, result, case)
    if onset_index is None:
        # No hazard onset means there is no instant to judge: falling back to trace[0] reads an
        # ego at standstill (closing 0, demand 0) and declares every such run trivially solvable.
        return {"schema": "scenario-value-v1", "criterion_version": CRITERION_VERSION,
                "verdict": "unknown_no_onset",
                "why": "运行未记录危险起始帧，无法判定可解性",
                "ego_failed": failure_from_events(result)[0],
                "failure_reasons": failure_from_events(result)[1]}
    onset = full_trace[onset_index]
    ego_speed = onset.get("ego_speed_mps") or 0.0
    actor_snapshot = ((onset.get("actors") or {}).get(hazard_actor) or {}) if hazard_actor else {}
    gap = actor_snapshot.get("clearance_proxy_m") if hazard_actor else onset.get("clearance_proxy_m")
    if gap is None:
        gap = onset.get("clearance_proxy_m")
    failed, reasons = failure_from_events(result)
    warm = result.get("warmup") or {}
    min_cruise = warm.get("target_speed_mps")
    if isinstance(min_cruise, (int, float)) and (warm.get("end_speed_mps") or 0.0) < 0.8 * min_cruise:
        # The ego never reached cruise speed, so no longitudinal hazard existed: report it
        # instead of silently counting the run as a meaningful failure or non-failure.
        return {"schema": "scenario-value-v1", "criterion_version": CRITERION_VERSION,
                "verdict": "invalid_unreached_speed",
                "why": (f"预热结束速度仅 {warm.get('end_speed_mps')} m/s，"
                        f"低于目标 {min_cruise} m/s 的 80%，纵向危险不存在"),
                "ego_failed": bool(failed), "failure_reasons": reasons,
                "warmup": warm, "judgement": "event_onset"}
    if not isinstance(gap, (int, float)):
        return {"schema": "scenario-value-v1", "criterion_version": CRITERION_VERSION,
                "verdict": "unknown",
                "why": "trace has no clearance_proxy_m, so solvability cannot be judged",
                "ego_failed": bool(failed), "failure_reasons": reasons,
                "judgement": "event_onset"}
    # Judge the hazard's own trajectory, not the jolt it caused: contact impulses produce
    # lateral spikes that say nothing about whether the manoeuvre was physically possible.
    trace = full_trace
    contact = result.get("collision_time_s")
    if isinstance(contact, (int, float)):
        # Exclude the last two frames before contact, not just the frames after it: the impulse
        # itself contaminates the samples at contact, and that contamination is what made the
        # same scenario read as physical in two runs and unphysical in the third.
        # A centred second difference touches +/-1 frame, so excluding the contact frame alone
        # is not enough: the frame before it still reads the spike. Exclude three frames.
        margin = 3 * float((case or {}).get("dt", 0.05)) if case else 0.15
        before = [row for row in full_trace
                  if (row.get("time_s") or 0.0) < contact - margin + 1e-9]
        if len(before) >= 3:
            trace = before
    dt = float((case or {}).get("dt", 0.05)) if case else 0.05
    motion = motion_consistency(trace, dt)
    consistent = motion.get("consistent")
    opponent_speed = (actor_snapshot.get("speed_mps") if hazard_actor
                      else onset.get("npc_speed_mps"))
    if not isinstance(opponent_speed, (int, float)):
        opponent_speed = None
    projected = projected_closing_speed(full_trace, onset_index, dt, actor_id=hazard_actor)
    report = evaluate(bool(failed), float(ego_speed), float(gap),
                      opponent_lat_accel_mps2=motion.get("max_lateral_accel_mps2"),
                      opponent_speed_mps=opponent_speed,
                      closing_override=projected)
    report["criterion_version"] = CRITERION_VERSION
    _closing = (projected if projected is not None
                else closing_speed(ego_speed, opponent_speed))
    report["avoidance"] = solvability(float(ego_speed), float(gap), float(_closing),
                                      None, None)
    report["opponent_speed_mps"] = opponent_speed
    report["closing_speed_mps"] = round(_closing, 3)
    # Name the yardstick: a projected closing speed and a speed-magnitude subtraction give
    # different demands, and a reader must be able to tell which one produced the verdict.
    report["closing_source"] = "projected_trajectory" if projected is not None else "speed_magnitude"

    # Admissible-state check: did the ego drive itself into an unavoidable state via speeding or
    # tailgating before the opponent's manoeuvre even began?
    admissible = admissible_solvability(
        float(ego_speed), float(gap), opponent_speed,
        actual_solvable=report["reference_solvable"])
    report["admissible_state"] = admissible
    if (bool(failed) and not report["reference_solvable"]
            and admissible["self_induced_unavoidable"] and consistent is not False):
        report["verdict"] = "valuable"
        report["why"] = admissible["why"]
        report["self_induced_unavoidable"] = True
    else:
        report["self_induced_unavoidable"] = False

    report["motion"] = motion
    if consistent is False:
        # The opponent teleported into the lane; any failure it caused is not a test case.
        report["verdict"] = "invalid_unphysical"
        report["why"] = motion.get("why")
    elif consistent is None and report.get("verdict") == "valuable":
        # An unverified scenario cannot be called valuable: physical consistency is a
        # precondition, not a bonus.
        report["verdict"] = "unverified_physics"
        report["why"] = motion.get("why")
    report["physically_consistent"] = consistent
    report["failure_reasons"] = reasons
    report["judgement"] = "event_onset"
    if case is not None:
        report["family"] = (case.get("recipe") or {}).get("family")
        report["warmup_s"] = case.get("warmup_s")
    return report


# --- 对手运动包络（从 trace 反算，不额外要求仿真记录） -----------------------------
MIN_LATERAL_FRAMES = 20   # 1 s at 20 Hz: minimum window to resolve the peak
OPPONENT_LAT_ACCEL_LIMIT_MPS2 = 3.0
OPPONENT_LAT_SPEED_LIMIT_MPS = 2.0


def _median3(series):
    """3-sample median filter: removes isolated solver spikes while keeping real ramps."""
    if len(series) < 3:
        return list(series)
    smoothed = [series[0]]
    for index in range(1, len(series) - 1):
        window = sorted(series[index - 1:index + 2])
        smoothed.append(window[1])
    smoothed.append(series[-1])
    return smoothed


def _second_difference(series, dt):
    """Largest |second difference| of a sampled series, i.e. peak acceleration.

    Computed on a median-filtered series: an isolated one-frame jump is solver noise, not a
    control input, and a single outlier must not decide whether a scenario is physical.
    """
    if len(series) < 3 or dt <= 0:
        return 0.0
    smoothed = _median3(series)
    peak = 0.0
    for index in range(1, len(smoothed) - 1):
        accel = (smoothed[index + 1] - 2.0 * smoothed[index] + smoothed[index - 1]) / (dt * dt)
        peak = max(peak, abs(accel))
    return peak


def _raw_second_difference(series, dt):
    """Unfiltered peak, reported alongside the filtered one so a spike stays visible."""
    if len(series) < 3 or dt <= 0:
        return 0.0
    peak = 0.0
    for index in range(1, len(series) - 1):
        accel = (series[index + 1] - 2.0 * series[index] + series[index - 1]) / (dt * dt)
        peak = max(peak, abs(accel))
    return peak


def _first_difference(series, dt):
    """Largest |first difference| of a sampled series, i.e. peak speed."""
    if len(series) < 2 or dt <= 0:
        return 0.0
    peak = 0.0
    for index in range(len(series) - 1):
        speed = (series[index + 1] - series[index]) / dt
        peak = max(peak, abs(speed))
    return peak


def _lateral_from_positions(trace):
    """Opponent offset perpendicular to the ego's travel direction, per frame.

    Used when the scenario has no `npc_lateral_m` (pedestrians and other non-lane-change
    actors). The ego's own displacement gives the forward axis, so the offset changes exactly
    like a lane change does: large while the intruder is beside the path, zero once it is on it.
    """
    rows = [row for row in trace
            if all(isinstance(row.get(key), (int, float))
                   for key in ("npc_x", "npc_y", "ego_x", "ego_y"))]
    if len(rows) < 3:
        return None
    forward = None
    series = []
    for index, row in enumerate(rows):
        if index > 0:
            dx = row["ego_x"] - rows[index - 1]["ego_x"]
            dy = row["ego_y"] - rows[index - 1]["ego_y"]
            norm = math.hypot(dx, dy)
            if norm > 1e-6:
                forward = (dx / norm, dy / norm)
        if forward is None:
            continue
        rx = row["npc_x"] - row["ego_x"]
        ry = row["npc_y"] - row["ego_y"]
        series.append(-rx * forward[1] + ry * forward[0])
    return series if len(series) >= 3 else None


def _lateral_accel_from_ground_truth(trace):
    """Peak lateral acceleration from the simulator's own acceleration vector.

    The component of `npc_accel_world` perpendicular to the opponent's own heading. This needs
    no differentiation and no ego-relative projection, so it stays valid for actors that do not
    change lanes (pedestrians, cyclists) and for curving routes. Supports both single-actor and
    multi-actor (`actors[aid]`) traces, applying the same 3-sample median filter per actor
    stream to reject isolated single-frame Chaos physics impulses.
    """
    streams = {}
    # Skip the first two frames: an actor is placed rather than driven on spawn, and the
    # reported acceleration there is not a manoeuvre.
    for row in trace[2:]:
        accel = row.get("npc_accel_world")
        yaw = row.get("npc_yaw_deg")
        if isinstance(accel, dict) and isinstance(yaw, (int, float)):
            ax, ay = accel.get("x"), accel.get("y")
            if isinstance(ax, (int, float)) and isinstance(ay, (int, float)):
                theta = math.radians(yaw)
                streams.setdefault("npc", []).append(abs(-ax * math.sin(theta) + ay * math.cos(theta)))
        actors_map = row.get("actors")
        if isinstance(actors_map, dict):
            for aid, st in actors_map.items():
                if not isinstance(st, dict):
                    continue
                m_acc = st.get("accel_world")
                m_yaw = st.get("yaw_deg")
                if isinstance(m_acc, dict) and isinstance(m_yaw, (int, float)):
                    ax, ay = m_acc.get("x"), m_acc.get("y")
                    if isinstance(ax, (int, float)) and isinstance(ay, (int, float)):
                        theta = math.radians(m_yaw)
                        streams.setdefault(aid, []).append(abs(-ax * math.sin(theta) + ay * math.cos(theta)))
    peaks = []
    for series in streams.values():
        smoothed = _median3(series)
        if smoothed:
            peaks.append(max(smoothed))
    if not peaks:
        return None
    return max(peaks)


def motion_consistency(trace, dt=0.05, limits=None):
    """Check the opponent's motion against a vehicle envelope, using the recorded trace.

    Returns a dict with the measured peaks and a verdict. When the trace carries no lateral
    series the result is explicitly `unknown` rather than silently `True`: a check that cannot
    see the motion must not certify it.
    """
    limit = limits or PHYSICAL_LIMITS
    ground_truth = _lateral_accel_from_ground_truth(trace)
    if ground_truth is not None:
        lat_limit = OPPONENT_LAT_ACCEL_LIMIT_MPS2
        consistent = ground_truth <= lat_limit + 1e-9
        return {"schema": "motion-consistency-v1", "available": True,
                "consistent": consistent,
                "why": ("横向运动在车辆包络内" if consistent else
                        f"横向加速度 {ground_truth:.2f} m/s² 超出 {lat_limit}"),
                "frames": len(trace),
                "source": "simulator_acceleration",
                "max_lateral_accel_mps2": round(ground_truth, 3),
                "max_lateral_speed_mps": None,
                "lateral_accel_limit_mps2": lat_limit,
                "lateral_speed_limit_mps": OPPONENT_LAT_SPEED_LIMIT_MPS}
    nominal_dt = dt
    lat_limit = OPPONENT_LAT_ACCEL_LIMIT_MPS2
    # Archived runs are not all sampled at the nominal dt: some record sparsely, and dividing by
    # the nominal step squared turns a 0.5 s gap into a four-digit acceleration. Derive the step.
    times = [row.get("time_s") for row in trace if isinstance(row.get("time_s"), (int, float))]
    if len(times) >= 3:
        gaps = sorted(times[index + 1] - times[index] for index in range(len(times) - 1))
        median_gap = gaps[len(gaps) // 2]
        if median_gap > 0:
            dt = median_gap
    lat_speed_limit = OPPONENT_LAT_SPEED_LIMIT_MPS

    lateral = [row.get("npc_lateral_m") for row in trace
               if isinstance(row.get("npc_lateral_m"), (int, float))]
    source = "npc_lateral_m"
    if len(lateral) < 3:
        # Non-lane-change actors (pedestrians, cyclists) carry no `npc_lateral_m`. Deriving the
        # offset from both actors' positions makes the check actor-agnostic instead of returning
        # unknown for every hazard that is not a car changing lanes.
        derived = _lateral_from_positions(trace)
        if derived is None:
            return {"schema": "motion-consistency-v1", "available": False,
                    "consistent": None,
                    "why": "trace 既无 npc_lateral_m，也不足以由位置反算横向偏移"}
        lateral, source = derived, "projected_from_positions"

    # A collision truncates the trace mid-manoeuvre. Measuring a peak on an incomplete series
    # understates it (a violent insert that collides on its first frames looks smooth), so an
    # unfinished manoeuvre is reported as unknown rather than as consistent.
    tail = lateral[-3:]
    still_moving = max(abs(tail[i + 1] - tail[i]) for i in range(len(tail) - 1)) > 0.05
    # A collision interrupts the lane change, and a short series cannot resolve the true peak
    # (a violent swerve truncated to a few frames looks smooth). So the requirement is a long
    # enough pre-contact observation window, not a finished manoeuvre: requiring completion would
    # systematically discard every scenario that actually causes contact.
    if len(lateral) < MIN_LATERAL_FRAMES:
        return {"schema": "motion-consistency-v1", "available": False,
                "consistent": None,
                "why": "横向运动在运行结束时仍未停止（很可能被碰撞截断），无法验证物理自洽",
                "frames": len(lateral)}

    # The first frame or two carry the spawn transient (an actor is placed, not driven), which
    # shows up as a multi-metre jump. It says nothing about the manoeuvre under test.
    if len(lateral) > 6:
        lateral = lateral[2:]
    lat_accel = _second_difference(lateral, dt)
    lat_speed = _first_difference(lateral, dt)
    problems = []
    if lat_accel > lat_limit + 1e-9:
        problems.append(f"横向加速度 {lat_accel:.2f} m/s² 超出 {lat_limit}")
    if lat_speed > lat_speed_limit + 1e-9:
        problems.append(f"横向速度 {lat_speed:.2f} m/s 超出 {lat_speed_limit}")
    if lat_accel > 100.0 or lat_speed > 100.0:
        if abs(dt - nominal_dt) <= 0.25 * nominal_dt:
            # Sampling is as expected, so the absurd number is the scenario: the opponent jumped.
            return {"schema": "motion-consistency-v1", "available": True, "consistent": False,
                    "why": (f"横向位移在 {dt:.3f}s 内跳变，等效加速度 {lat_accel:.0f} m/s²、"
                            f"横向速度 {lat_speed:.0f} m/s，远超车辆包络"),
                    "max_lateral_accel_mps2": round(lat_accel, 1),
                    "max_lateral_speed_mps": round(lat_speed, 1),
                    "frames": len(lateral), "source": source, "sample_dt_s": round(dt, 4)}
        return {"schema": "motion-consistency-v1", "available": False, "consistent": None,
                "why": (f"推导结果不合理（a_lat={lat_accel:.1f} m/s², "
                        f"v_lat={lat_speed:.1f} m/s），采样间隔 dt={dt:.3f}s 不足以可信求导"),
                "frames": len(lateral), "source": source, "sample_dt_s": round(dt, 4)}
    return {"schema": "motion-consistency-v1", "available": True,
            "consistent": not problems,
            "why": "; ".join(problems) if problems else "横向运动在车辆包络内",
            "frames": len(lateral),
            "source": source,
            "final_lateral_m": round(lateral[-1], 3),
            "max_lateral_accel_mps2": round(lat_accel, 3),
            "max_lateral_accel_raw_mps2": round(_raw_second_difference(lateral, dt), 3),
            "max_lateral_speed_mps": round(lat_speed, 3),
            "lateral_accel_limit_mps2": lat_limit,
            "lateral_speed_limit_mps": lat_speed_limit}


# --- 缺陷分类：唯一定义处，所有报告都必须调用它 --------------------------------
COMFORTABLE_DECEL_MPS2 = 4.0   # routine comfortable braking, half the emergency limit


def classify_defect(required_decel_mps2, limits=None, self_induced_unavoidable=False):
    """Classify why the ego failed, from the braking the situation demanded.

    Kept in one place on purpose: two reports once used different cutoffs (0.5x and 0.25x of the
    limit) and gave the same scenario two different labels.
    """
    limit = (limits or PHYSICAL_LIMITS)["decel_mps2"]
    if self_induced_unavoidable:
        req_val = None if (required_decel_mps2 is None or math.isinf(float(required_decel_mps2))) else round(float(required_decel_mps2), 3)
        return {"class": "self_induced_unavoidable",
                "why": (f"实际状态所需 {req_val} m/s² 超出物理极限 {limit}，但合规参考状态下可解："
                        "主车因自身超速或跟车过近将自己置入不可避状态"),
                "required_decel_mps2": req_val,
                "comfortable_decel_mps2": COMFORTABLE_DECEL_MPS2, "decel_limit_mps2": limit}
    if not isinstance(required_decel_mps2, (int, float)):
        return {"class": "unknown", "why": "无法计算所需减速度",
                "required_decel_mps2": None, "comfortable_decel_mps2": COMFORTABLE_DECEL_MPS2,
                "decel_limit_mps2": limit}
    required = float(required_decel_mps2)
    if required > limit + 1e-9:
        return {"class": "unavoidable",
                "why": f"所需 {required:.2f} m/s² 已超物理极限 {limit}，场景不可解",
                "required_decel_mps2": round(required, 3),
                "comfortable_decel_mps2": COMFORTABLE_DECEL_MPS2, "decel_limit_mps2": limit}
    if required < COMFORTABLE_DECEL_MPS2:
        return {"class": "decision_limited",
                "why": (f"所需仅 {required:.2f} m/s²，低于常规制动 {COMFORTABLE_DECEL_MPS2}"
                        f"（极限 {limit}）：主车不是刹不住，而是没及时反应或没预判"),
                "required_decel_mps2": round(required, 3),
                "comfortable_decel_mps2": COMFORTABLE_DECEL_MPS2, "decel_limit_mps2": limit}
    return {"class": "actuation_limited",
            "why": (f"所需 {required:.2f} m/s²，介于常规制动 {COMFORTABLE_DECEL_MPS2} 与极限 "
                    f"{limit} 之间：需要接近极限的制动，执行能力是约束"),
            "required_decel_mps2": round(required, 3),
            "comfortable_decel_mps2": COMFORTABLE_DECEL_MPS2, "decel_limit_mps2": limit}


def admissible_solvability(ego_speed_mps, gap_m, opponent_speed_mps=None, limits=None,
                           actual_solvable=None):
    """Dual-state solvability check: distinguish physics-doomed from ego-self-induced failure.

    When `actual_solvable` is False (the ego at its actual speed and headway cannot avoid contact
    even under optimal braking/steering), we ask a counterfactual question:
    Had the ego obeyed the admissible speed limit `v_limit` and maintained the minimum safe time
    headway `T_min` at the moment the opponent's manoeuvre began, would the hazard have been
    solvable?

    If YES -> the scenario is NOT physics-doomed; the ego drove itself into an unavoidable state
    (`self_induced_unavoidable` = True), which is a high-value defect rather than an invalid test.
    """
    limit = limits or PHYSICAL_LIMITS
    v_limit = float(limit.get("admissible_speed_limit_mps", 7.5))
    t_min = float(limit.get("admissible_min_headway_s", 1.0))

    v_adm = min(float(ego_speed_mps), v_limit)
    g_adm = max(float(gap_m), v_adm * t_min)

    adm_solvable, adm_req, decel_limit = reference_solvable(
        v_adm, g_adm, limit, opponent_speed_mps)
    if actual_solvable is None:
        actual_solvable, _, _ = reference_solvable(
            ego_speed_mps, gap_m, limit, opponent_speed_mps)

    speeding = float(ego_speed_mps) > v_limit + 0.2
    tailgating = float(gap_m) < v_adm * t_min - 0.2
    self_induced = (not actual_solvable) and bool(adm_solvable) and (speeding or tailgating)
    causes = []
    if speeding:
        causes.append(f"超速({ego_speed_mps:.2f}>{v_limit:.2f}m/s)")
    if tailgating:
        causes.append(f"跟车过近(gap={gap_m:.2f}<{v_adm * t_min:.2f}m)")
    why = (f"实际状态不可解，但合规状态(v≤{v_limit}m/s, T≥{t_min}s)下所需仅 "
           f"{adm_req:.2f} m/s² ≤ {decel_limit}：主车因 {'、'.join(causes)} 自致不可避"
           if self_induced else None)
    return {
        "admissible_solvable": bool(adm_solvable),
        "admissible_ego_speed_mps": round(v_adm, 3),
        "admissible_gap_m": round(g_adm, 3),
        "admissible_required_decel_mps2": None if math.isinf(adm_req) else round(adm_req, 3),
        "speeding": speeding,
        "tailgating": tailgating,
        "self_induced_unavoidable": self_induced,
        "why": why,
    }


def search_guidance(result):
    """Continuous search guidance signal, strictly isolated from `evaluate_result` verdicts.

    Returns a dictionary with `min_clearance_m` and a continuous `danger_score` in [0, 1+]
    that a search algorithm can use to rank non-colliding candidates and bracket local minima
    (absorbing C2CFuzz / E1's intermediate-target guidance idea).

    CRITICAL INVARIANT: This function is NEVER called by `evaluate_result`, `evaluate`, or
    `classify`, and its output must never alter a scenario's `verdict`.
    """
    trace = result.get("trace") or []
    clears = [float(row["clearance_proxy_m"]) for row in trace
              if isinstance(row.get("clearance_proxy_m"), (int, float))]
    min_clr = min(clears) if clears else None
    if min_clr is None:
        return {"guidance_only": True, "min_clearance_m": None, "danger_score": 0.0}
    # Continuous score: higher means closer to collision. > 1.0 when boxes overlap (min_clr <= 0).
    score = 1.0 / (1.0 + max(0.0, min_clr)) + (1.0 if min_clr <= 0 else 0.0)
    return {
        "guidance_only": True,
        "min_clearance_m": round(min_clr, 3),
        "danger_score": round(score, 4),
    }


def steering_threshold_closing_speed(limits=None, shift_m=None):
    """Closing speed below which "steer-able" always implies "brake-able".

    Both branches coincide until this threshold. Solving "brake infeasible" at the gap where
    steering just becomes feasible gives c* = 2*a_max*(t_need - tau), with t_need the lateral
    manoeuvre time. Below c* the steering branch can never rescue a scenario, so a judge that
    reports it as a separate escape route is being honest but redundant.

    At the default envelope c* is about 23.5 m/s (85 km/h); this framework operates at 1-6 m/s,
    which is why the branch changed no verdict in the ablation.
    """
    limit = limits or PHYSICAL_LIMITS
    shift = limit.get("lateral_clearance_m", 2.0) if shift_m is None else float(shift_m)
    t_need = lateral_maneuver_time(shift, limit["lat_accel_mps2"], limit["lat_speed_mps"])
    return max(0.0, 2.0 * limit["decel_mps2"] * (t_need - limit.get("actuation_lag_s", 0.0)))
