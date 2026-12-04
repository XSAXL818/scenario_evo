"""No-model repeats and stability/signal diagnostics, never a policy-failure verdict."""
import json
import math
from .performance import PerformanceMonitor
from .pipeline import write_json
from .suite_domain import validate_case, canonical_hash

# Engineering review tolerances, not comfort/safety limits or a statistical test.
STABILITY = {'jerk_exposure_s': {'absolute':0.2,'relative':0.2},
    'rms_jerk_mps3': {'absolute':2.0,'relative':0.2},
    'p95_abs_jerk_mps3': {'absolute':4.0,'relative':0.2},
    'max_abs_jerk_mps3': {'absolute':5.0,'relative':0.2}}


def diagnose_signal(result, dt=0.05):
    rows=result['trace'];start=result['periodic']['reference_state']['time_s']
    residuals=[];samples=0;ego_switches=0;npc_switches={}
    for previous,current in zip(rows,rows[1:]):
        if current['time_s']<start:continue
        samples+=1
        obs=current.get('ego_observation');prev=previous.get('ego_observation')
        if obs and prev:
            heading=math.radians(obs['yaw_deg'])
            dv=[(obs['velocity_world_mps'][k]-prev['velocity_world_mps'][k])/dt for k in ('x','y')]
            derived=dv[0]*math.cos(heading)+dv[1]*math.sin(heading)
            residuals.append(current['performance']['accel_lon_raw_mps2']-derived)
        else:
            # Old traces only have scalar speed, so report a weaker approximation explicitly.
            derived=(current['ego_speed_mps']-previous['ego_speed_mps'])/dt
            residuals.append(current['performance']['accel_lon_raw_mps2']-derived)
        def mode(row, aid=None):
            c=row['ego_next_control'] if aid is None and 'ego_next_control' in row else (
                {'throttle':row['ego_throttle'],'brake':row['ego_brake']} if aid is None else row['npc_execution'][aid]['command'])
            return 'brake' if c['brake']>.05 else 'throttle' if c['throttle']>.05 else 'coast'
        if {mode(previous),mode(current)}=={'brake','throttle'}:ego_switches+=1
        for aid in current.get('npc_execution',{}):
            if aid in previous.get('npc_execution',{}) and {mode(previous,aid),mode(current,aid)}=={'brake','throttle'}:
                npc_switches[aid]=npc_switches.get(aid,0)+1
    filters={}
    # Same raw signal, several causal filters; never silently replace primary config.
    for count in (3,5,9):
        config={**result['performance']['config'],'accel_filter_samples':count}
        monitor=PerformanceMonitor(dt,config)
        for row in rows:monitor.sample(row['time_s'],row['performance']['accel_lon_raw_mps2'],{})
        filters[str(count)]=monitor.summary(start_s=start)['comfort']
    return {'schema':'periodic-signal-diagnostic-v1','sample_pairs':samples,
        'accel_vs_velocity_difference_rmse_mps2':math.sqrt(sum(x*x for x in residuals)/len(residuals)) if residuals else None,
        'derivative_source':'world_velocity_projection' if rows[-1].get('ego_observation') else 'scalar_speed_approximation',
        'ego_throttle_brake_switches':ego_switches,'npc_throttle_brake_switches':npc_switches,
        'filter_sensitivity':filters,'note':'滤波窗口为3/5/9个过去及当前样本；阈值参考不变，诊断不是失效结论。'}


def compare_runs(results, expected_repeats):
    successful=[r for r in results if r.get('valid') and r.get('periodic')]
    observations=[]
    for result in successful:
        phase=result['performance']['online_phase']
        comfort=phase['comfort']
        if any(key not in comfort for key in STABILITY):
            monitor=PerformanceMonitor(0.05,result['performance']['config'])
            for row in result['trace']:monitor.sample(row['time_s'],row['performance']['accel_lon_raw_mps2'],{})
            comfort=monitor.summary(start_s=result['periodic']['reference_state']['time_s'])['comfort']
        observations.append({'progress_m':result['periodic']['ego_progress_after_gate_m'],
            'collision':result['any_collision'],'comfort':comfort,'safety':phase['safety']})
    comparison={}
    for key,tolerance in STABILITY.items():
        values=[r['comfort'].get(key) for r in observations]
        values=[v for v in values if v is not None]
        mean=sum(values)/len(values) if values else None
        spread=max(values)-min(values) if values else None
        limit=max(tolerance['absolute'],tolerance['relative']*abs(mean)) if mean is not None else None
        comparison[key]={'values':values,'range':spread,'mean':mean,'review_limit':limit,
            'within_review_limit':spread<=limit if spread is not None and len(values)==len(observations) and len(values)>1 else None}
    enough=len(successful)==len(results) and len(successful)>=expected_repeats+1
    collision_agrees=len({r['collision'] for r in observations})<=1
    stable=enough and collision_agrees and all(c['within_review_limit'] is True for c in comparison.values())
    return {'schema':'periodic-repeat-stability-v1','evaluation_status':'stable_in_these_repeats' if stable else 'needs_review',
        'successful_runs':len(successful),'required_runs':expected_repeats+1,'all_runs_valid':enough,
        'collision_agreement':collision_agrees,'comfort_review_criteria':STABILITY,'comparisons':comparison,
        'observations':observations,'failure_claim':None,
        'note':'比较原始执行与无模型回放；工程一致性检查，不是统计显著性、位级确定性或自车责任判定。'}


def repeat_online(args):
    from .suite_runtime import SuiteRuntime
    case=validate_case(json.loads(args.case.read_text(encoding='utf-8')))
    if not case.get('periodic',{}).get('complete'):raise ValueError('要求完整周期决策流')
    source=args.case.parent/'result.json'
    if not source.is_file():raise ValueError('需要与scenario.json并列的原始result.json')
    original=json.loads(source.read_text(encoding='utf-8'))
    if original['content_hash']!=case['content_hash']:raise ValueError('原始运行指纹不匹配')
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    results=[original];failures=[]
    # Attaching the RGB camera changes the physics result, so a replay must mirror the
    # original's sensor configuration or the audit compares two different setups.
    original_video=original.get('video')
    for index in range(args.runs):
        try:
            result=SuiteRuntime().run(case,recording_dir=out/f'video_{index:02d}' if original_video else None,
                periodic_failure=lambda data,i=index:write_json(out/f'partial_{i:02d}.json',data))
            write_json(out/f'replay_{index:02d}.json',result)
            if canonical_hash([d['response'] for d in result['periodic']['decisions']])!=canonical_hash([d['response'] for d in case['periodic']['decisions']]):
                raise ValueError('回放未完整执行保存命令')
            results.append(result)
            print(f"repeat={index+1} valid={result['valid']} collision={result['any_collision']}",flush=True)
        except Exception as exc:
            failures.append({'index':index,'error_type':type(exc).__name__,'error':str(exc)})
            results.append({'valid':False})
            write_json(out/f'failed_{index:02d}.json',failures[-1])
            print(f'repeat={index+1} failed={type(exc).__name__}',flush=True)
    stability=compare_runs(results,args.runs)
    report={'schema':'periodic-repeat-audit-v1','case_hash':case['content_hash'],
        'status':'complete' if not failures else 'incomplete','llm_calls':0,
        'original_recorded_video':bool(original_video),
        'stability':stability,'failures':failures,
        'signal_diagnostics':[diagnose_signal(r,case['dt']) for r in results if r.get('valid')]}
    write_json(out/'audit.json',report)
    print(f"REPEAT_ONLINE: {out} {stability['evaluation_status']}",flush=True)
    return report
