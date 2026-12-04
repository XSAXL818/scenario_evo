"""Measure the first restart in an isolated straight queue, from recorded states only."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
import os
from pathlib import Path


@dataclass(frozen=True)
class Rule:
    min_gap_m: float = 6.0
    additional_space_m: float = 1.0
    open_dwell_s: float = 0.5
    start_speed_mps: float = 0.5
    start_dwell_s: float = 0.3
    start_travel_m: float = 0.15
    review_wait_s: float = 2.0


DEFAULT = Rule()
EPS = 1e-6


def _number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError('missing_or_nonfinite_state')
    return x


def _intervals(mask):
    start = None
    for i, value in enumerate([*mask, False]):
        if value and start is None:
            start = i
        elif not value and start is not None:
            yield start, i - 1
            start = None


def _samples(case, result):
    if (case.get('schema') != 'carla-test-case-v2' or case['recipe']['family'] != 'brake_then_merge'
            or not case.get('continuation') or case.get('traffic_lights') != 'fixed_green_for_isolated_interaction'
            or case.get('npc_safety', {}).get('mode') != 'avoid_background_collisions'):
        raise ValueError('unsupported_scenario')
    if (result.get('case_id') != case['id'] or result.get('content_hash') != case['content_hash']
            or result.get('policy') != case['policy']):
        raise ValueError('scenario_result_mismatch')
    if result.get('valid') is not True or result.get('any_collision') is not False:
        raise ValueError('invalid_collision_or_missing_monitor')
    b = result['branching']
    if (b.get('prefix_comparison') or {}).get('within_tolerance') is not True:
        raise ValueError('prefix_not_comparable')
    fork = _number(b['decision_state']['time_s'])
    dt = _number(case['dt'])
    if dt != 0.05 or result.get('route_complete') is not False:
        raise ValueError('unsupported_step_or_route_end')
    route = case['route']
    if not route:
        raise ValueError('unknown_route_geometry')
    origin = route[0]
    yaw = math.radians(_number(origin['yaw']))
    if any(abs((_number(p['yaw']) - origin['yaw'] + 180) % 360 - 180) > 3 + EPS or
           abs((_number(p['y']) - origin['y'])*math.cos(yaw) - (_number(p['x']) - origin['x'])*math.sin(yaw)) > 0.5 + EPS
           for p in route):
        raise ValueError('route_not_straight')
    actors = {a['id'] for a in case['actors']}
    if len(actors) != 2:
        raise ValueError('requires_two_queue_vehicles')
    rows = [r for r in result['trace'] if _number(r['time_s']) >= fork - EPS]
    if not rows or abs(rows[0]['time_s'] - fork) > EPS:
        raise ValueError('missing_fork_sample')
    samples = []
    for i, r in enumerate(rows):
        t = r['time_s']
        if i and abs(t - rows[i-1]['time_s'] - dt) > EPS:
            raise ValueError('discontinuous_trace')
        if set(r['actors']) != actors or abs(_number(r['lateral_offset_m'])) > 0.75:
            raise ValueError('unknown_actor_or_ego_off_corridor')
        # This rule is deliberately restricted to the observed two-car queue.
        # A disappearing/swapping leader or a vehicle leaving the corridor is unknown, not empty road.
        queue = []
        for aid, a in r['actors'].items():
            longitudinal = _number(a['longitudinal_m'])
            if longitudinal <= 0 or abs(_number(a['route_lateral_m'])) > 1.5:
                raise ValueError('queue_geometry_out_of_scope')
            gap = _number(a['clearance_proxy_m'])
            if gap <= 0:
                raise ValueError('uncertain_gap_geometry')
            queue.append((longitudinal, aid, gap))
        long_m, nearest, gap = min(queue)
        if i and nearest != samples[0][1]:
            raise ValueError('queue_order_changed')
        progress, speed = _number(r['progress_m']), _number(r['ego_speed_mps'])
        if i == 0 and (speed > 0.35 or any(_number(a['speed_mps']) > 0.35 for a in r['actors'].values())):
            raise ValueError('not_a_queue_stop')
        samples.append((t, nearest, gap, progress + long_m, progress, speed))
    if len(samples) < 2:
        raise ValueError('insufficient_post_fork_samples')
    if abs(samples[-1][0] - _number(result['simulated_time_s'])) > EPS:
        raise ValueError('incomplete_trace_tail')
    return samples


def _empty_assessment(rule):
    return {'schema': 'queue-recovery-v1', 'rule': asdict(rule), 'status': 'insufficient_evidence',
              'review_candidate': False, 'failure_claim': None, 'release': None, 'ego_start': None,
              'latency_from_onset_s': None, 'latency_from_confirmation_s': None}


def evaluate_recovery(case, result, rule=DEFAULT):
    try:
        samples = _samples(case, result)
    except (ValueError, KeyError, TypeError) as exc:
        return {**_empty_assessment(rule), 'schema': 'queue-recovery-v2', 'reason': str(exc)}
    raw = _assess_samples(samples, rule)
    cycles = evaluate_queue_cycles(case, result, rule)
    if cycles['status'] != 'observed':
        return {**_empty_assessment(rule), 'schema': 'queue-recovery-v2', 'reason': cycles.get('reason')}
    first = cycles['cycles'][0]
    return {**first['assessment'], 'schema': 'queue-recovery-v2', 'scope': 'first_paired_stop_cycle',
            'cycle_end_reason': first['end_reason'], 'unsegmented_review_candidate': raw['review_candidate']}


def _assess_samples(samples, rule):
    report = _empty_assessment(rule)
    if len(samples) < 2:
        return {**report, 'reason': 'insufficient_cycle_samples'}
    times, nearest, gaps, front, ego, speeds = zip(*samples)
    ts = lambda i: round(times[i], 4)
    report.update(fork_time_s=ts(0), end_time_s=ts(-1), nearest_actor=nearest[0],
                  initial_gap_proxy_m=round(gaps[0], 4), samples=len(times))

    start = None
    for a, b in _intervals([s >= rule.start_speed_mps for s in speeds]):
        confirm = next((j for j in range(a, b+1) if times[j]-times[a]+EPS >= rule.start_dwell_s
                        and ego[j]-ego[a]+EPS >= rule.start_travel_m), None)
        if confirm is not None:
            start = a
            report['ego_start'] = {'onset_s': ts(a), 'confirmed_s': ts(confirm)}
            break

    # Forward movement of nearest car is in the fixed road frame (independent of ego retreat).
    # Current separation and newly freed space are separate checks; commands/throttle are never inputs.
    opened = [gap >= rule.min_gap_m and pos-front[0] >= rule.additional_space_m
              for gap, pos in zip(gaps, front)]
    episodes = []
    for a, b in _intervals(opened):
        confirmed = next((j for j in range(a,b+1) if times[j]-times[a]+EPS >= rule.open_dwell_s), None)
        if confirmed is not None:
            episodes.append((a, confirmed, b))
    report['confirmed_openings'] = len(episodes)
    if not episodes:
        if start is not None:
            status = 'ego_started_without_confirmed_opening'
        elif any(opened) or times[-1]-times[0]+EPS < rule.open_dwell_s:
            status = 'opening_unconfirmed'
        else:
            status = 'no_opening_observed'
        return {**report, 'status': status}

    # Judge the first sustained opening only. Never join waits across a re-blockage.
    a, confirmed, b = episodes[0]
    report['release'] = {'onset_s': ts(a), 'confirmed_s': ts(confirmed), 'last_open_sample_s': ts(b),
                         'gap_proxy_at_onset_m': round(gaps[a], 4), 'front_advance_at_onset_m': round(front[a]-front[0], 4)}
    # A future censoring/early launch must not retrospectively trigger an online-style gate.
    # Only uninterrupted stationary evidence counts; creeping is neither a restart nor a verified stop.
    for j in range(confirmed, b+1):
        if (start is not None and j >= start) or speeds[j] > 0.35 or abs(ego[j]-ego[0]) > 0.30:
            break
        if times[j]-times[confirmed]+EPS >= rule.review_wait_s:
            report.update(review_candidate=True, review_gate_time_s=ts(j))
            break
    if start is not None and a <= start <= b:
        report.update(status='restarted_in_opening', latency_from_onset_s=round(times[start]-times[a], 4),
                      latency_from_confirmation_s=round(times[start]-times[confirmed], 4))
    elif start is not None and start < a:
        report['status'] = 'ego_started_before_opening'
    elif b < len(times)-1:
        report['status'] = 'opening_closed_before_restart'
    else:
        report['status'] = 'no_restart_by_trace_end'
    return report


def _motion_bouts(samples, speeds, position_index, rule):
    bouts = []
    for a, b in _intervals([v >= rule.start_speed_mps for v in speeds]):
        confirm = next((i for i in range(a, b+1) if samples[i][0]-samples[a][0]+EPS >= rule.start_dwell_s
                        and samples[i][position_index]-samples[a][position_index]+EPS >= rule.start_travel_m), None)
        if confirm is not None:
            bouts.append({'onset_s': round(samples[a][0], 4), 'confirmed_s': round(samples[confirm][0], 4),
                          'last_motion_sample_s': round(samples[b][0], 4)})
    return bouts


def evaluate_queue_cycles(case, result, rule=DEFAULT):
    """Reset the reference after an observed joint stop, not after a scheduled brake.

    Pair stops and geometric openings are distinct observations. A stopped leader
    with a large gap is not proof that movement is forbidden or that the road is blocked.
    """
    report = {'schema': 'queue-cycles-v1', 'status': 'insufficient_evidence', 'rule': asdict(rule),
              'paired_stop_rule': {'speed_max_mps': 0.35, 'dwell_s': 1.0, 'position_drift_max_m': 0.3},
              'cycles': [], 'paired_stops': [], 'nearest_motion_bouts': [], 'ego_motion_bouts': [],
              'review_candidate': False, 'failure_claim': None}
    try:
        samples = _samples(case, result)
        states = {r['time_s']: r for r in result['trace']}
        nearest = samples[0][1]
        front_speeds = [_number(states[s[0]]['actors'][nearest]['speed_mps']) for s in samples]
        if any(v < 0 or s[5] < 0 for v,s in zip(front_speeds, samples)):
            raise ValueError('negative_speed')
    except (ValueError, KeyError, TypeError) as exc:
        return {**report, 'reason': str(exc)}
    report['nearest_motion_bouts'] = _motion_bouts(samples, front_speeds, 3, rule)
    report['ego_motion_bouts'] = _motion_bouts(samples, [s[5] for s in samples], 4, rule)
    report['nearest_actor'] = nearest
    anchors = [(0, None)]
    stationary = [front <= 0.35 and s[5] <= 0.35 for front,s in zip(front_speeds, samples)]
    for a,b in _intervals(stationary):
        if a == 0:
            continue  # First anchor is the already-observed common stop gate.
        confirmed = None
        since = a
        for i in range(a,b+1):
            if abs(samples[i][3]-samples[since][3]) > 0.3 or abs(samples[i][4]-samples[since][4]) > 0.3:
                since = i
            if samples[i][0]-samples[since][0]+EPS < 1.0:
                continue
            confirmed = i
            break
        if confirmed is None:
            continue
        a = since
        last_anchor = anchors[-1][0]
        changed = max(abs(samples[a][3]-samples[last_anchor][3]), abs(samples[a][4]-samples[last_anchor][4])) >= 0.5
        motion = any(last_anchor < i < a and (front_speeds[i] >= rule.start_speed_mps or samples[i][5] >= rule.start_speed_mps)
                     for i in range(last_anchor+1,a))
        if not (changed and motion):
            continue
        report['paired_stops'].append({'onset_s': round(samples[a][0],4), 'confirmed_s': round(samples[confirmed][0],4),
            'gap_proxy_m': round(samples[confirmed][2],4), 'interpretation': 'pair_stationary_not_a_right_of_way_judgment'})
        anchors.append((confirmed,a))
    for index,(anchor, _) in enumerate(anchors):
        end = anchors[index+1][1] if index+1 < len(anchors) else len(samples)-1
        assessment = _assess_samples(samples[anchor:end+1], rule)
        if index+1 < len(anchors) and assessment['status'] == 'no_restart_by_trace_end':
            assessment['status'] = 'no_restart_before_pair_stop'
        report['cycles'].append({'id': index+1, 'anchor_s': round(samples[anchor][0],4),
            'end_s': round(samples[end][0],4), 'end_reason': 'paired_stop_confirmed' if index+1 < len(anchors) else 'trace_end',
            'nearest_position_reference_m': round(samples[anchor][3],4), 'assessment': assessment})
    report.update(status='observed', review_candidate=any(c['assessment']['review_candidate'] for c in report['cycles']),
                  confirmed_pair_restops=max(0,len(anchors)-1))
    return report


def audit_files(pairs, output):
    """Re-score immutable evidence; sources and results are paired explicitly, including independent replays."""
    from .suite_domain import validate_case
    if output.exists():
        raise FileExistsError('诊断输出已存在，请指定新文件')
    report = {'schema': 'queue-recovery-audit-v2', 'analyzer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'runs': []}
    for case_file, result_file in pairs:
        case_bytes, result_bytes = case_file.read_bytes(), result_file.read_bytes()
        case, result = validate_case(json.loads(case_bytes)), json.loads(result_bytes)
        def source(path, data):
            return {'path': Path(os.path.relpath(path, output.parent)).as_posix(), 'sha256': hashlib.sha256(data).hexdigest()}
        item = {'case_id': case['id'], 'proposal_id': case.get('continuation', {}).get('proposal', {}).get('id'),
                'scenario': source(case_file, case_bytes), 'result': source(result_file, result_bytes),
                'assessment': evaluate_recovery(case, result), 'queue_cycles': evaluate_queue_cycles(case, result), 'sensitivity': []}
        for key, values in [('additional_space_m', (0.5, 1.5)), ('open_dwell_s', (0.25, 0.75)), ('min_gap_m', (5.5, 6.5))]:
            for value in values:
                alt = evaluate_recovery(case, result, replace(DEFAULT, **{key: value}))
                cycles = evaluate_queue_cycles(case, result, replace(DEFAULT, **{key: value}))
                item['sensitivity'].append({'changed': {key: value}, 'cycle_statuses': [c['assessment']['status'] for c in cycles['cycles']],
                    'cycle_review_candidate': cycles['review_candidate'], **{k: alt[k] for k in
                    ('status','review_candidate','latency_from_onset_s','latency_from_confirmation_s')}})
        report['runs'].append(item)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    return report


def export_suite_reanalysis(suite_file, output):
    """Preserve the original evidence; publish versioned diagnoses in a separate suite."""
    from .pipeline import write_json
    from .suite_domain import validate_case
    from .suite_export import export_case
    suite_file = suite_file.resolve()
    root = suite_file.parent
    source_bytes = suite_file.read_bytes()
    manifest = json.loads(source_bytes)
    tree_file = root / 'tree.json'
    tree_bytes = tree_file.read_bytes()
    tree = json.loads(tree_bytes)
    if manifest.get('status') != 'complete' or tree.get('status') != 'complete':
        raise ValueError('only_completed_suites_can_be_reanalyzed')
    prepared = []
    for entry in manifest['cases']:
        case_file = (root / entry['path']).resolve()
        if not case_file.is_relative_to(root):
            raise ValueError('source_case_path_outside_suite')
        result_file = case_file.with_name('result.json')
        raw = result_file.read_bytes()
        result = json.loads(raw)
        case = validate_case(json.loads(case_file.read_bytes()))
        if case['id'] != entry['id'] or entry['hash'] != case['content_hash']:
            raise ValueError('source_manifest_case_mismatch')
        result['branching']['queue_recovery'] = evaluate_recovery(case,result)
        result['branching']['queue_cycles'] = evaluate_queue_cycles(case,result)
        if result['branching']['queue_cycles']['status'] != 'observed':
            raise ValueError('source_trace_cannot_be_analyzed')
        result['diagnostic_reanalysis'] = {'analyzer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'source_result': Path(os.path.relpath(result_file, output / 'cases' / entry['id'])).as_posix(),
            'source_result_sha256': hashlib.sha256(raw).hexdigest(), 'new_simulation': False, 'new_llm_request': False}
        result['branching']['evaluation_note'] = '基于原轨迹按实际两车再次停稳分段；重新计时不代表路权或失效判断'
        prepared.append((entry,case,result))
    output.mkdir(parents=True, exist_ok=False)
    for entry,case,result in prepared:
        folder = output / 'cases' / entry['id']
        entry['exports'] = export_case(case,folder)
        write_json(folder/'result.json',result)
        node = next(n for n in tree['nodes'][1:] if n['id'] == entry['id'])
        node['branching'] = result['branching']
    manifest['mode'] = 'diagnostic_reanalysis'
    tree['mode'] = 'diagnostic_reanalysis'
    tree['analysis_only'] = True
    tree['source_tree_sha256'] = hashlib.sha256(tree_bytes).hexdigest()
    tree['source_suite_sha256'] = hashlib.sha256(source_bytes).hexdigest()
    tree['source_suite'] = Path(os.path.relpath(suite_file, output)).as_posix()
    write_json(output/'suite.json',manifest)
    write_json(output/'tree.json',tree)
    write_json(output/'decision_output.json',json.loads((root/'decision_output.json').read_bytes()))
    return output/'suite.json'
