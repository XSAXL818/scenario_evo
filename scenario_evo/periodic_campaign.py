"""One fixed-policy scenario, repeated feedback decisions, and an exported saved stream."""
import copy
import json
import math
import time
from .config import ROOT
from .pipeline import write_json
from .suite_domain import validate_case,canonical_hash
from .value import evaluate_result, failure_from_events


def evaluate_prefix(result, case):
    """Turn a prefix-phase failure into a value verdict.

    Judgement instant is the opponent's manoeuvre onset (first trace row with a non-empty
    `event_triggered`), using that row's ego speed and clearance proxy as (v, d). Judging at the
    collision frame instead would classify every sudden insertion as unavoidable and silently
    discard precisely the defects the generator exists to find.
    """
    trace = result.get("trace") or []
    onset = next((row for row in trace if row.get("event_triggered")), None)
    if onset is None:
        onset = trace[0] if trace else {}
    ego_speed = onset.get("ego_speed_mps") or 0.0
    gap = onset.get("clearance_proxy_m")
    failed, _reasons = failure_from_events(result)  # events only, no severity/RSS/TTC
    if not isinstance(gap, (int, float)):
        return {"schema": "scenario-value-v1", "verdict": "unknown",
                "why": "prefix trace has no clearance_proxy_m, so solvability cannot be judged",
                "ego_failed": bool(failed), "severity": severity}
    return evaluate_result(result, case)

from .interaction import interaction_hash
from .suite_export import export_case
from .suite_runtime import SuiteRuntime
from .performance import CONFIG
from .periodic import SMOOTHING,CONTROLLER_V2,PHYSICS_V2,GUARD_V3,SCHEDULE_V3,GATE_V3
from .performance import RSS_V1


def compact(value):
    if isinstance(value,float):return round(value,4)
    if isinstance(value,dict):return {k:compact(v) for k,v in value.items()}
    if isinstance(value,list):return [compact(v) for v in value]
    return value


def build_pending_case(base, interval, duration, start_mode, rule=None):
    """Wrap a raw multi-actor prefix case into an unexecuted v3 periodic case."""
    case=copy.deepcopy(base);case['id']='online_case'
    if rule and rule!='none':
        # Optional rule dimension: hold the nearest red light ahead of the ego for the whole run.
        case['rule']={'hold_red_nearest':True,'schema':'rule-v1'}
    case['periodic']={'schema':'carla-periodic-control-v3','interval_s':interval,'duration_s':duration,
        'metric_config':dict(CONFIG),'smoothing':dict(SMOOTHING),'reference_state':None,'decisions':[],'complete':False}
    case['periodic'].update(controller=copy.deepcopy(CONTROLLER_V2),physics=dict(PHYSICS_V2),start_mode=start_mode,
        guard=dict(GUARD_V3),schedule=dict(SCHEDULE_V3),gate=dict(GATE_V3),rss=dict(RSS_V1))
    case['content_hash']=interaction_hash(case);validate_case(case)
    return case


def run_online(args):
    base=validate_case(json.loads(args.case.read_text(encoding='utf-8')))
    if 'periodic' in base or 'continuation' in base:raise ValueError('online 输入要求原始双背景车前缀')
    case=build_pending_case(base,args.interval,args.duration,args.start_mode,getattr(args,"rule",None))
    expected=math.ceil(args.duration/args.interval)
    if expected>args.max_requests:raise ValueError('请求预算不足以覆盖全部周期，请缩短时长或增加max-requests')
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    started=time.perf_counter();client=None;messages=[];records=[];reasoning=None
    status={'schema':'periodic-campaign-v1','status':'running','task':args.task,'mode':args.mode,
        'source_case_hash':base['content_hash'],'policy':base['policy'],'start_mode':args.start_mode,
        'feedback':getattr(args,'feedback','full'),'objective':getattr(args,'objective','degrade'),
        'temperature':getattr(args,'temperature',None),
        'budget':{'request_limit':args.max_requests,'planned_requests':expected,'observed_token_guard':args.max_tokens,
                  'wall_limit_s':args.wall_budget,'output_limit_per_request':args.output_tokens},'decisions_applied':0}
    def save():
        write_json(out/'manifest.json',status);write_json(out/'decisions.json',records)
        write_json(out/'llm_usage.json',client.records if client else [])
    write_json(out/'pending_scenario.json',case)
    prompt=(ROOT/'prompts/periodic_interactor.txt').read_text(encoding='utf-8')
    (out/'prompt.txt').write_text(prompt,encoding='utf-8');status['prompt_hash']=canonical_hash(prompt)
    save()

    def hook(payload):
        remaining_wall=args.wall_budget-(time.perf_counter()-started)
        usage=sum((r.get('usage') or {}).get('total_tokens',0) for r in client.records) if client else 0
        if remaining_wall<=1 or len(messages)>=args.max_requests or usage>=args.max_tokens:
            raise RuntimeError('周期活动预算耗尽；保留已执行证据，不静默补全命令')
        request=compact({**payload,'task':args.task,'interval_s':args.interval,
            'search_direction':'seek_performance_degradation_of_fixed_ego_not_improve_score',
            'metric_reference':CONFIG,'rule':'原策略固定，最近1秒实测指标和执行约束驱动联合动作，无未来命令'})
        if getattr(args,'feedback','full')=='none':
            # Ablation: the generator still sees the scene and its own past commands, but no
            # measured performance, criteria or stagnation signal to steer the search.
            request.pop('metrics',None)
            request.pop('metric_reference',None)
            request['feedback']='none：本条件不提供实测性能指标与判据，只给当前场景状态与自身历史命令'
        elif getattr(args,'objective','degrade')=='avoidable':
            # Primary-objective fix: proximity alone rewards "let the ego drive fast at a slow
            # car". An avoidable violation is one where the ego had the braking authority to
            # stay out of the RSS envelope, i.e. a policy failure rather than a hard scenario.
            request['objective']='avoidable_worsening'
            request['objective_rule']=('本条件的成功标准不是"离前车更近"，而是"制造自车本可以避免、却没有避免的冲突"。'
                'metrics.avoidability 给出：avoidable_violation_exposure_s 是可避免冲突的暴露时长，'
                'avoidable_violation_frames 是相应帧数，unavoidable_* 则是即使按声明最大制动也无法避免的部分。'
                '每个周期要让 avoidable 部分比上一周期更长或 worst_avoidable_margin_m 更负；'
                '靠把前车刹死、让自车无路可走得到的 unavoidable 深度不算成功，也不会提高这一指标。')
        elif getattr(args,'objective','degrade')=='monotone':
            # Treatment: an explicit pressure requirement instead of a severity level to reach.
            # The system prompt is unchanged, so this differs from the baseline by one payload key.
            # The required dimension follows --task so the task ablation tests one change at a time.
            if args.task=='comfort':
                worsening='实测 jerk 超限时长或峰值必须比上一周期更大'
            elif args.task=='safety':
                worsening='实测最小RSS余量必须比上一周期更负，或最小TTC必须比上一周期更短'
            else:
                worsening='实测最小RSS余量必须比上一周期更负，或jerk超限时长必须比上一周期更长'
            request['objective']='monotone_worsening'
            request['objective_rule']=(f'每个周期结束时，{worsening}；'
                '已经达到某个severity级别不算完成搜索。若本周期没有让该维度变差，先判断刚才的动作'
                '为什么没有产生压力（是自车没动、是前车让路太早、还是阻挡被解除），再改变阻挡关系或释放顺序。')
        index=payload['index'];folder=out/'requests'/f'{index:03d}';folder.mkdir(parents=True)
        write_json(folder/'input.json',request)
        before=time.perf_counter()
        try:
            if client:
                response=client.ask('periodic_interactor',request,max_tokens=args.output_tokens,timeout_s=min(90,remaining_wall),
                    reasoning_effort=reasoning)
            elif args.mode=='random':
                # External baseline: uniform random action per actor, no model, deterministic seed.
                import random
                rng=random.Random(int(getattr(args,'seed',0))*100003+index)
                choices=[{'type':'follow','speed_mps':rng.uniform(0.5,5.0)},
                         {'type':'hold'},{'type':'brake','value':rng.uniform(0.2,0.8)}]
                actions=[{'actor':a['id'],'action':copy.deepcopy(rng.choice(choices))} for a in case['actors']]
                response={'reason':'随机搜索基线：每个背景车独立均匀采样动作，不使用模型与指标',
                    'commands':actions}
            elif args.mode=='cooperate':
                # Reference policy: every background car just proceeds at its own cruise speed.
                # No adversarial timing at all, so any metric worse than this run is attributable
                # to the generator's choices, not to the scene being intrinsically hard.
                commands=[{'actor':a['id'],'action':{'type':'follow',
                    'speed_mps':max(0.5,min(7.0,float(a.get('cruise_speed_mps',3.0))))}}
                    for a in case['actors']]
                response={'reason':'合作基线：所有背景车立即以各自巡航速度放行，不施加对抗时序',
                    'commands':commands}
            else:
                low_comfort=request['metrics']['recent']['comfort']['jerk_exposure_s']>0
                action={'type':'follow','speed_mps':1.5 if low_comfort else 2.5}
                response={'reason':'规则联调：根据最近jerk超限时长选择缓和/常规跟进，非LLM',
                    'commands':[{'actor':a['id'],'action':action} for a in case['actors']]}
            write_json(folder/'output.json',response)
            messages.append({'index':index,'wall_time_s':time.perf_counter()-before})
            print(f"decision={index} t={payload['time_s']:.2f} mode={args.mode}",flush=True)
            return response
        finally:save()

    def checkpoint(record):
        record['request_hash']=canonical_hash(json.loads((out/'requests'/f'{record["index"]:03d}'/'input.json').read_text(encoding='utf-8')))
        records.append(record);status['decisions_applied']=len(records);save()

    try:
        if args.mode=='llm':
            from .llm import ChatClient
            client=ChatClient(getattr(args,'temperature',None))
            reasoning=client.periodic_reasoning(args.reasoning_effort)
            status['llm']={'model':client.model,'reasoning_requested':args.reasoning_effort,'reasoning_effective':reasoning}
            save()
        runtime=SuiteRuntime()
        result=runtime.run(case,recording_dir=out/'video' if args.record else None,periodic_hook=hook,periodic_checkpoint=checkpoint,
            periodic_failure=lambda evidence:write_json(out/'partial_evidence.json',evidence))
        if not records:
            # The ego finished (collided, stalled, or the interaction never triggered) before the
            # periodic phase began. That is a result, not an error: a prefix-phase collision is
            # exactly one of the failures this generator exists to produce.
            result['phase']='prefix';result['prefix_only']=True
            result['value']=evaluate_prefix(result,case)
            folder=out/'cases'/case['id'];folder.mkdir(parents=True,exist_ok=True)
            write_json(folder/'result.json',result)
            write_json(out/'suite.json',{'schema':'carla-test-suite-v1','status':'prefix_only',
                'mode':'periodic_'+args.mode,'policy':runtime.policy,
                'cases':[{'id':case['id'],'family':case['recipe']['family'],
                    'hash':case.get('content_hash'),'valid':result.get('valid'),
                    'value':result['value']}]})
            status.update(status='prefix_only',valid=result.get('valid'),
                stop_reason=result.get('stop_reason'),value_verdict=result['value']['verdict'],
                simulated_time_s=result.get('simulated_time_s'))
            print(f'ONLINE_CAMPAIGN(prefix_only): {out}',flush=True)
            return out
        case['periodic'].update(reference_state=result['periodic']['reference_state'],decisions=records,complete=True)
        case['content_hash']=interaction_hash(case);validate_case(case)
        result['content_hash']=case['content_hash']
        folder=out/'cases'/case['id'];exports=export_case(case,folder);write_json(folder/'result.json',result)
        write_json(out/'suite.json',{'schema':'carla-test-suite-v1','status':'complete','mode':'periodic_'+args.mode,
            'policy':runtime.policy,'cases':[{'id':case['id'],'family':case['recipe']['family'],'path':f'cases/{case["id"]}/scenario.json',
                'hash':case['content_hash'],'valid':result['valid'],'failure_labels':result['failure_labels'],'exports':exports}]})
        status.update(status='complete',valid=result['valid'],stop_reason=result['periodic']['stop_reason'],
            simulated_time_s=result['simulated_time_s'],case_hash=case['content_hash'])
    except Exception as exc:
        status.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:
        status['wall_time_s']=time.perf_counter()-started;save()
    print(f'ONLINE_CAMPAIGN: {out}',flush=True)
