"""Check archived online requests, simulation freeze evidence and saved-stream replay.

Read-only CARLA/LLM validation: this command only reads files and writes an audit report.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario_evo.suite_domain import canonical_hash, validate_case
from scenario_evo.pipeline import write_json


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def audit(folder, replay_path):
    case = validate_case(read(folder / 'cases/online_case/scenario.json'))
    live = read(folder / 'cases/online_case/result.json')
    replay = read(replay_path)
    manifest = read(folder / 'manifest.json')
    require(manifest['status'] == 'complete', '运行未完成')
    require(live['content_hash'] == case['content_hash'] == manifest['case_hash'], '案例指纹不一致')
    require(live['valid'] and replay['valid'], '执行或回放无效')
    require(replay['periodic']['mode'] == 'saved_decision_replay', '回放模式错误')
    decisions = live['periodic']['decisions']
    repeated = replay['periodic']['decisions']
    require(len(decisions) == len(repeated) == manifest['decisions_applied'], '回放决策数量变化')
    require(canonical_hash(decisions) == canonical_hash(case['periodic']['decisions']), '导出决策流变化')
    for original, again in zip(decisions, repeated):
        index = original['index']
        request = read(folder / 'requests' / f'{index:03d}' / 'input.json')
        response = read(folder / 'requests' / f'{index:03d}' / 'output.json')
        require(original['request_hash'] == canonical_hash(request), '请求快照指纹不一致')
        require(response == original['response'] == again['response'], '模型输出/执行/回放动作不一致')
        require(request['index'] == index and request['time_s'] == original['state']['time_s'], '请求时刻不一致')
        require(again['comparison']['within_tolerance'], '回放状态超出容差')
        for record in (original, again):
            require(record['pause']['simulation_unchanged'] and record['pause']['before'] == record['pause']['after'],
                    '决策期间仿真变化')
    for result in (live, replay):
        rows = result['trace']
        require(all(abs(b['time_s']-a['time_s']-case['dt']) < 1e-6 for a, b in zip(rows, rows[1:])), '采样步长不连续')
        require(all('performance' in r for r in rows), '缺少逐帧指标')
        for metrics in (result['performance']['summary'], result['performance']['online_phase']):
            require(metrics['safety']['tet_s'] <= metrics['observed_duration_s']+1e-6, '多车危险时长重复累加')
    comparisons = [d['comparison'] for d in repeated]
    usage = read(folder / 'llm_usage.json')
    report = {'schema': 'periodic-archive-audit-v1', 'status': 'passed', 'case_hash': case['content_hash'],
        'decisions': len(decisions), 'request_hashes_verified': True, 'responses_equal_on_replay': True,
        'simulation_frozen_at_all_decisions': True, 'dt_s': case['dt'],
        'decision_times_s': [d['state']['time_s'] for d in decisions],
        'maximum_state_delta': {k: max(v[k] for c in comparisons for v in c['deltas'].values())
                                for k in ('position_m', 'speed_mps', 'yaw_deg')},
        'maximum_time_delta_s': max(c['time_delta_s'] for c in comparisons),
        'live': {'progress_after_gate_m': live['periodic']['ego_progress_after_gate_m'],
                 'any_collision': live['any_collision'], 'performance': live['performance']['online_phase']},
        'replay': {'progress_after_gate_m': replay['periodic']['ego_progress_after_gate_m'],
                   'any_collision': replay['any_collision'], 'performance': replay['performance']['online_phase']},
        'usage': {'requests': len(usage), 'tokens': sum((u.get('usage') or {}).get('total_tokens', 0) for u in usage),
                  'api_wall_s': sum(u['wall_time_s'] for u in usage)},
        'scope': 'observable_state_tolerance_not_bit_exact_simulation_or_fault_attribution'}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--replay', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError('核验结果路径已存在')
    report = audit(args.run, args.replay or args.run / 'replay.json')
    write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
