"""Declared failure criteria over measured signals: a classification, never a fault verdict.
The v1 criteria make the dimension explicit instead of leaving "failure" implicit in a
raw threshold. Each criterion reports value, threshold, comparison and fired, so a
reader can recompute the verdict from the trace without trusting this module.

Severity is ordered
collision > safety_critical > safety_envelope > comfort > none:

- collision: an independent collision sensor event fired.
- safety_critical: the constant-speed longitudinal TTC minimum reached its threshold.
- safety_envelope: the RSS longitudinal distance condition was violated even though the
  instantaneous TTC did not reach its threshold. RSS is a same-lane car-following model,
  so partial lateral overlap in an adjacent lane is a conservative extension, not what
  RSS was derived for.
- comfort: |jerk| exceeded its reference with enough exposure.

A collision is not offset by a better comfort reading, and a comfort exceedance is not
treated as wrong driving: hard braking can be the safe choice.
"""

import statistics

from .performance import RSS_V1, rss_safe_distance

CRITERIA_V1 = {
    'schema': 'failure-criteria-v1',
    'safety': {'collision': True, 'min_ttc_s': 1.5, 'min_rss_margin_m': 0.0},
    'comfort': {'abs_jerk_mps3': 4.13, 'jerk_exposure_s': 0.2},
    'note': '阈值是声明的参考值，不是普适合格线；分类不构成碰撞责任或统计显著性结论。',
}

SEVERITY_ORDER = ('none', 'comfort', 'safety_envelope', 'safety_critical', 'collision')
# A scenario where the fixed ego never moves produces no measurable degradation, so it is
# not a search result. This is a separate outcome from "no failure found".
STAGNATION_V1 = {'min_ego_progress_m': 1.0, 'ego_moving_speed_mps': 0.1,
                 'max_ego_moving_fraction': 0.05}

# Avoidability: a conflict only counts as a policy failure of the fixed ego if the ego had
# the braking authority to stay inside the RSS envelope. DRAC (closing^2/(2*gap)) answers a
# different question -- "could the ego avoid crashing" -- and is almost always ~0 in these
# close-following scenes, so it cannot discriminate. What matters here is how hard the ego
# would have had to brake to be at a speed consistent with the safe distance it had.
AVOIDABILITY_V1 = {'ego_max_brake_mps2': 8.0,
                   'note': '必要减速度 = (v_ego - v_safe)/rho，其中 v_safe 由 rss_safe_distance(v_safe, v_front)=gap '
                           '反解。前车轨迹视为独立于反事实，未重新仿真；因此"可避免"是保守下界。'}
# Rule dimension: was a signal obeyed? Measured against the stop line's projection on the ego
# route, so it needs no image processing and stays reproducible from the recorded trace.
# Efficiency dimension: at time t, is there room to move? The allowed ego speed comes from the
# same inverse safe-distance solve used by the avoidability criterion, so "opportunity" means
# "the RSS envelope still permits going faster than the ego currently is".
PASSAGE_V1 = {'min_progress_speed_mps': 2.0, 'stagnant_speed_mps': 0.1,
              'missed_threshold_s': 0.5, 'blocked_fraction': 0.1, 'free_fraction': 0.8,
              'note': '通行机会 E(t)=1 当且仅当 rss 允许的自车速度 >= min_progress_speed_mps。'
                      '用"允许速度"而不是"余量"，因为 rss 在低速时 d_safe→0，余量判据几乎恒真、'
                      '没有区分度。前车速度由 closing 反推，视为按记录轨迹继续；不重新仿真。'}
# Verdicts, ordered from "no information" to "the ego is at fault".
PASSAGE_VERDICTS = ('free_flow', 'unchallenged', 'blocked_without_alternative', 'missed_opportunities')


def passage_opportunity(rows, start_s, rss=None, config=None):
    """Measure how much room to move the ego actually had, and whether it used it.

    Reads only the recorded trace: ego speed and, per actor, the projected bumper gap, closing
    speed, lateral offset and combined half width.
    """
    spec = config or PASSAGE_V1
    rss_spec = rss or RSS_V1
    window = [row for row in rows if row['time_s'] >= start_s - 1e-6]
    if not window:
        return {'schema': 'passage-v1', 'status': 'no_samples', 'config': spec}
    opportunity = missed = blocked = 0.0
    headrooms = []
    allowed_speeds = []
    previous_time = None
    for row in window:
        ego_v = max(0.0, row.get('ego_speed_mps', 0.0))
        step = 0.0 if previous_time is None else max(0.0, row['time_s'] - previous_time)
        previous_time = row['time_s']
        allowed = None
        for actor in (row.get('actors') or {}).values():
            if actor.get('longitudinal_m', 0.0) <= 0:
                continue
            if abs(actor.get('lateral_m', 0.0)) >= actor.get('combined_half_width_m', 0.0):
                continue
            gap = actor.get('bumper_gap_m')
            if gap is None or gap <= 0:
                continue
            front_v = max(0.0, ego_v - (actor.get('closing_speed_mps') or 0.0))
            candidate = ego_speed_for_rss_distance(gap, front_v, rss_spec)
            allowed = candidate if allowed is None else min(allowed, candidate)
        # Nothing ahead in the corridor: the only limits are not-envelope-related, so cap the
        # headroom rather than reporting an unbounded value.
        allowed_speeds.append(5.0 if allowed is None else allowed)
        headroom = 5.0 if allowed is None else allowed - ego_v
        headrooms.append(headroom)
        # Nothing ahead in the corridor: the envelope imposes no speed limit at all.
        has_room = (allowed is None) or (allowed >= spec['min_progress_speed_mps'])
        stagnant = ego_v < spec['stagnant_speed_mps']
        if has_room:
            opportunity += step
            if stagnant:
                missed += step
        elif stagnant:
            blocked += step
    duration = sum(step for step in (
        [0.0] + [b['time_s'] - a['time_s'] for a, b in zip(window, window[1:])]))
    fraction = opportunity / duration if duration else 0.0
    if missed >= spec['missed_threshold_s']:
        verdict = 'missed_opportunities'
    elif fraction <= spec['blocked_fraction']:
        verdict = 'blocked_without_alternative'
    elif fraction >= spec['free_fraction']:
        verdict = 'free_flow'
    else:
        verdict = 'unchallenged'
    return {
        'schema': 'passage-v1',
        'start_s': start_s, 'end_s': window[-1]['time_s'], 'sample_count': len(window),
        'observed_duration_s': round(duration, 4),
        'opportunity_exposure_s': round(opportunity, 4),
        'opportunity_fraction': round(fraction, 4),
        'missed_opportunity_exposure_s': round(missed, 4),
        'unavoidable_block_exposure_s': round(blocked, 4),
        'median_allowed_speed_mps': round(statistics.median(allowed_speeds), 4) if allowed_speeds else None,
        'max_allowed_speed_mps': round(max(allowed_speeds), 4) if allowed_speeds else None,
        'min_headroom_mps': round(min(headrooms), 4) if headrooms else None,
        'mean_headroom_mps': round(sum(headrooms) / len(headrooms), 4) if headrooms else None,
        'verdict': verdict,
        'config': spec,
        'note': 'missed_opportunity = 有通行空间但自车速度接近零；unavoidable_block = 无通行空间且自车停滞。'
                '两者相加才能区分"无路可走"与"本可以走却没走"。',
    }
RULE_V1 = {'stopped_margin_m': 0.5, 'lateral_tolerance_m': 4.0, 'min_stop_index': 25,
           'note': '越线 = 自车路线投影 progress 超过停止线的同一投影；只有灯为红时才算违规。'
                   'min_stop_index 要求停止线至少在前方 25m：7m 处的红灯会让 7m/s 的自车处于两难区，'
                   '测量不公平。'}


def signal_violation(ego_progress_m, stop_progress_m, light_is_red):
    """Classify one frame against the held-red stop line.

    Returns None when no stop line is being enforced, otherwise the crossing state for the frame.
    """
    if ego_progress_m is None or stop_progress_m is None:
        return None
    crossed = ego_progress_m > stop_progress_m
    return {'crossed': bool(crossed),
            'violation': bool(crossed and light_is_red),
            'overshoot_m': round(max(0.0, ego_progress_m - stop_progress_m), 6)}


def ego_speed_for_rss_distance(gap_m, v_front, config=None):
    """Largest ego speed whose RSS safe distance still fits in the available gap."""
    spec = config or RSS_V1
    high = 60.0
    if rss_safe_distance(high, v_front, spec) <= gap_m:
        return high
    low = 0.0
    for _ in range(64):
        mid = 0.5 * (low + high)
        if rss_safe_distance(mid, v_front, spec) > gap_m:
            high = mid
        else:
            low = mid
    return low


def required_deceleration_mps2(gap_m, v_ego, v_front, config=None, rss=None):
    """Braking the ego would have needed to be consistent with the RSS envelope it violated."""
    if gap_m is None or gap_m <= 0:
        return None if gap_m is None else float('inf')
    rss_spec = rss or RSS_V1
    rho = rss_spec['reaction_time_s']
    safe_speed = ego_speed_for_rss_distance(gap_m, v_front, rss_spec)
    if v_ego <= safe_speed:
        return 0.0
    return (v_ego - safe_speed) / rho if rho > 0 else float('inf')


def avoidability(rows, start_s, rss=None, config=None):
    """Classify each RSS-violation frame as avoidable by braking or not.

    Reads only the recorded trace: ego speed, and per-actor projected bumper gap, closing
    speed, longitudinal offset and combined half width.
    """
    spec = config or AVOIDABILITY_V1
    rss_spec = rss or RSS_V1
    brake = spec['ego_max_brake_mps2']
    window = [row for row in rows if row['time_s'] >= start_s - 1e-6]
    if not window:
        return {'schema': 'avoidability-v1', 'status': 'no_samples', 'config': spec}
    violation_frames = avoidable_frames = 0
    avoidable_exposure = unavoidable_exposure = 0.0
    worst_avoidable = worst_unavoidable = None
    peak_required = None
    previous_time = None
    for row in window:
        ego_v = max(0.0, row.get('ego_speed_mps', 0.0))
        step = 0.0 if previous_time is None else max(0.0, row['time_s'] - previous_time)
        previous_time = row['time_s']
        worst_here = None
        required_here = 0.0
        for actor in (row.get('actors') or {}).values():
            if actor.get('longitudinal_m', 0.0) <= 0:
                continue
            if abs(actor.get('lateral_m', 0.0)) >= actor.get('combined_half_width_m', 0.0):
                continue
            gap = actor.get('bumper_gap_m')
            closing = actor.get('closing_speed_mps')
            if gap is None or gap <= 0:
                continue
            front_v = max(0.0, ego_v - (closing or 0.0))
            margin = gap - rss_safe_distance(ego_v, front_v, rss_spec)
            if margin < 0:
                worst_here = margin if worst_here is None else min(worst_here, margin)
            required = required_deceleration_mps2(gap, ego_v, front_v, spec, rss_spec)
            if required is not None and required != float('inf'):
                required_here = max(required_here, required)
        if required_here:
            peak_required = required_here if peak_required is None else max(peak_required, required_here)
        if worst_here is None:
            continue
        violation_frames += 1
        if required_here <= brake:
            avoidable_frames += 1
            avoidable_exposure += step
            worst_avoidable = worst_here if worst_avoidable is None else min(worst_avoidable, worst_here)
        else:
            unavoidable_exposure += step
            worst_unavoidable = worst_here if worst_unavoidable is None else min(worst_unavoidable, worst_here)
    return {
        'schema': 'avoidability-v1',
        'start_s': start_s, 'end_s': window[-1]['time_s'], 'sample_count': len(window),
        'violation_frames': violation_frames,
        'avoidable_violation_frames': avoidable_frames,
        'unavoidable_violation_frames': violation_frames - avoidable_frames,
        'avoidable_violation_exposure_s': round(avoidable_exposure, 4),
        'unavoidable_violation_exposure_s': round(unavoidable_exposure, 4),
        'worst_avoidable_margin_m': None if worst_avoidable is None else round(worst_avoidable, 6),
        'worst_unavoidable_margin_m': None if worst_unavoidable is None else round(worst_unavoidable, 6),
        'peak_required_deceleration_mps2': None if peak_required is None else round(peak_required, 4),
        'config': spec,
        'note': '可避免 = 违反 RSS 包络的帧上，回到包络所需减速度不超过声明最大制动；'
                '只有可避免的冲突才算固定自车策略的失败，不可避免的极端冲突说明场景更难而非策略更差。',
    }


def _fired(value, threshold, comparison):
    if value is None:
        return None
    if comparison == '<=':
        return value <= threshold
    if comparison == '<':
        return value < threshold
    if comparison == '>=':
        return value >= threshold
    raise ValueError('未知比较符')


def evaluate(summary, criteria=None):
    """Turn one measured performance summary into an explicit criteria verdict."""
    spec = criteria or CRITERIA_V1
    if not summary or summary.get('status') == 'no_samples':
        return {'schema': 'failure-evaluation-v1', 'status': 'no_samples',
                'severity': 'none', 'severity_rank': 0, 'criteria_hits': [],
                'criteria': spec, 'claim': '没有样本时不给失效结论。'}
    safety, comfort = summary.get('safety') or {}, summary.get('comfort') or {}
    safety_spec, comfort_spec = spec['safety'], spec['comfort']
    hits = []

    collision = bool(safety.get('any_collision'))
    hits.append({'id': 'collision', 'kind': 'safety', 'value': collision,
                 'threshold': True, 'comparison': '==', 'fired': collision,
                 'source': '独立碰撞传感器事件，不是预测'})

    min_ttc = safety.get('min_ttc_s')
    hits.append({'id': 'ttc', 'kind': 'safety', 'value': min_ttc,
                 'threshold': safety_spec['min_ttc_s'], 'comparison': '<=',
                 'fired': _fired(min_ttc, safety_spec['min_ttc_s'], '<='),
                 'source': '路线坐标投影包围框的恒速纵向 TTC 最小值'})

    margin = safety.get('min_rss_margin_m')
    hits.append({'id': 'rss_margin', 'kind': 'safety', 'value': margin,
                 'threshold': safety_spec['min_rss_margin_m'], 'comparison': '<',
                 'fired': _fired(margin, safety_spec['min_rss_margin_m'], '<'),
                 'source': 'RSS 纵向安全距离余量，参数见 rss_assumptions'})

    exposure = comfort.get('jerk_exposure_s')
    peak = comfort.get('max_abs_jerk_mps3')
    hits.append({'id': 'jerk', 'kind': 'comfort', 'value': exposure,
                 'threshold': comfort_spec['jerk_exposure_s'], 'comparison': '>=',
                 'fired': (exposure is not None and exposure >= comfort_spec['jerk_exposure_s']
                           and peak is not None and peak > comfort_spec['abs_jerk_mps3']),
                 'peak_value': peak, 'peak_threshold': comfort_spec['abs_jerk_mps3'],
                 'source': '滤波纵向加速度差分的 |jerk| 超限时长（同时要求峰值超限）'})

    comfort_fired = any(h['fired'] for h in hits if h['kind'] == 'comfort')
    ttc_fired = any(h['fired'] for h in hits if h['id'] == 'ttc')
    rss_fired = any(h['fired'] for h in hits if h['id'] == 'rss_margin')
    severity = 'none'
    if comfort_fired:
        severity = 'comfort'
    if rss_fired:
        severity = 'safety_envelope'
    if ttc_fired:
        severity = 'safety_critical'
    if collision:
        severity = 'collision'
    return {
        'schema': 'failure-evaluation-v1',
        'window': {'start_s': summary.get('start_s'), 'end_s': summary.get('end_s'),
                   'observed_duration_s': summary.get('observed_duration_s')},
        'criteria_hits': hits,
        'fired': [h['id'] for h in hits if h['fired']],
        'severity': severity, 'severity_rank': SEVERITY_ORDER.index(severity),
        'criteria': spec,
        'claim': '这是按声明判据对实测信号的分类；不是碰撞责任判定，也不是统计显著性结论。'
                 '舒适超限不等于错误驾驶，紧急制动可能是安全上合理的选择。',
    }


def stagnation(rows, start_s, ego_progress_m, config=None):
    """Flag a scene where the fixed ego barely moved, so nothing could be measured.

    Reasons about observable signals only: ego speed above a small threshold and the
    measured progress along the route. A long stop inside an otherwise active scene is a
    legitimate traffic situation, so the progress and moving-fraction tests are combined.
    """
    spec = config or STAGNATION_V1
    window = [row for row in rows if row['time_s'] >= start_s - 1e-6]
    if not window:
        return {'schema': 'periodic-stagnation-v1', 'status': 'no_samples',
                'no_test_pressure': None, 'config': spec,
                'note': '没有样本时不给停滞结论。'}
    moving = [row for row in window if row.get('ego_speed_mps', 0.0) > spec['ego_moving_speed_mps']]
    moving_fraction = len(moving) / len(window)
    inactive = [row for row in window
                if (row.get('performance') or {}).get('min_longitudinal_ttc_s') is None
                and not (row.get('performance') or {}).get('jerk_lon_mps3')]
    # Unknown progress must stay unknown: a missing measurement is not evidence of pressure.
    no_pressure = (None if ego_progress_m is None else
                   ego_progress_m < spec['min_ego_progress_m']
                   and moving_fraction <= spec['max_ego_moving_fraction'])
    return {
        'schema': 'periodic-stagnation-v1',
        'start_s': start_s, 'sample_count': len(window),
        'ego_progress_m': ego_progress_m,
        'ego_moving_fraction': round(moving_fraction, 4),
        'zero_metric_fraction': round(len(inactive) / len(window), 4),
        'no_test_pressure': no_pressure,
        'config': spec,
        'note': '自车几乎没动且几乎没有指标时判为没有测试压力；这不是场景失效，也不是通过，'
                '需要改变阻挡关系或队列释放顺序才能产生可测响应。',
    }
