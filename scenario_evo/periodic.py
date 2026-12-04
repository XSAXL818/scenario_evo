"""Validated joint actions and integer-frame periodic scheduling, with faithful replay."""
import copy
import math
from .branching import number, compare_states
from .performance import CONFIG, RSS_V1

LIMITS = {'position_m':1.5, 'speed_mps':0.5, 'yaw_deg':10.0, 'time_s':1.0}
SMOOTHING = {'drive_target_accel_mps2':2.0, 'drive_target_decel_mps2':3.0}
CONTROLLER_V2 = {'lateral': {'K_P':0.8,'K_D':0.08,'K_I':0.02,'dt':0.05},
    'longitudinal': {'K_P':0.8,'K_D':0.1,'K_I':0.02,'dt':0.05},
    'max_brake':0.6,'max_throttle':0.6,'max_steering':0.45}
PHYSICS_V2 = {'substepping':True,'max_substep_delta_time':0.01,'max_substeps':5}
# v3 replacements for the two run-to-run divergence amplifiers measured on replay_01.
# The v2 guard switched from PID control to a fixed 0.85 brake at a hard +0.1 m/s
# threshold, so a float-level physics difference flipped 0.85 brake against 0.6
# throttle in one frame. The v3 law is continuous in the overshoot and reaches full
# brake at a configured overshoot, so it never has a discontinuity to amplify.
GUARD_V3 = {'mode':'continuous_escalation','max_brake':0.85,'full_brake_overshoot_mps':0.25}
# v2 anchored the decision schedule to the run's own stop-gate frame. Gate jitter of
# one or two frames shifted every decision time, so states were compared at different
# simulation times. v3 snaps the live fork to the interval grid and replays on the
# case's stored absolute decision clock.
SCHEDULE_V3 = {'live_fork':'interval_grid','replay_clock':'reference_time'}
GATE_V3 = {'dwell_s':1.0,'enter_speed_mps':0.35,'leave_speed_mps':0.5}
# Families the periodic online interface accepts. Extending a family means proving its prefix
# reaches the stop gate and that every actor carries exactly one prefix event.
PERIODIC_FAMILIES = ('brake_then_merge','queue_chain','platoon_release','cutin_online','queue_occupy')
# Families that keep a car in the adjacent lane through the prefix. With the stop gate the ego
# drives past that car and halts behind whatever blocks its own lane, so merging from behind it
# would collide; taking over as soon as the prefix events complete keeps it ahead.
EVENTS_COMPLETE_FAMILIES = ('cutin_online','queue_occupy')


def guard_escalation(overshoot_mps, config):
    """Continuous panic-brake request: zero at the safe limit, full brake at configured overshoot."""
    if overshoot_mps <= 0:
        return 0.0
    ramp = config['full_brake_overshoot_mps']
    return config['max_brake'] * min(1.0, overshoot_mps / ramp)


def execution_feedback(rows, now_s, window_s=1.0):
    """Completed control frames, distinct from current-state measurements."""
    recent=[r for r in rows if now_s-window_s-1e-6<=r['time_s']<now_s-1e-6 and r.get('npc_execution')]
    if not recent:
        return {'status':'no_completed_control_samples'}
    actors={}
    for aid in recent[-1]['npc_execution']:
        samples=[r['npc_execution'][aid] for r in recent]
        limited=[s for s in samples if s['guard_blocker'] is not None]
        driving=[s for s in samples if s['requested_speed_mps'] is not None]
        actors[aid]={'sample_count':len(samples),'guard_limited_samples':len(limited),
            'guard_fraction':len(limited)/len(samples),
            'last_actual_speed_mps':samples[-1]['actual_speed_mps'],
            'last_requested_speed_mps':samples[-1]['requested_speed_mps'],
            'last_limited_speed_mps':samples[-1]['limited_speed_mps'],
            'mean_drive_target_shortfall_mps':sum(s['requested_speed_mps']-s['limited_speed_mps'] for s in driving)/len(driving) if driving else None,
            'mean_guard_speed_reduction_mps':sum(s['slew_speed_mps']-s['limited_speed_mps'] for s in driving)/len(driving) if driving else None,
            'blockers':sorted({s['guard_blocker']['actor'] for s in limited})}
    return {'schema':'npc-execution-feedback-v1','start_s':recent[0]['time_s'],'end_s':recent[-1]['time_s'],
        'window_s':window_s,'actors':actors,'unique_guard_frames':sum(any(s['guard_blocker'] for s in r['npc_execution'].values()) for r in recent),
        'note':'已完成控制帧；actual速度是命令施加前观测，目标不是已实现速度。'}


def traffic_context(states):
    """Measured signed relations in the compiled route frame, not model estimates."""
    ego_relative = {aid: {key: s[key] for key in ('longitudinal_m', 'lateral_m', 'bumper_gap_m',
        'closing_speed_mps', 'combined_half_width_m')} for aid, s in states.items()}
    pairs = []
    ids = sorted(states)
    for i, first in enumerate(ids):
        for second in ids[i+1:]:
            rear, front = sorted((first, second), key=lambda aid: states[aid]['longitudinal_m'])
            a, b = states[rear], states[front]
            pairs.append({'rear': rear, 'front': front,
                'center_gap_m': b['longitudinal_m']-a['longitudinal_m'],
                'projected_bumper_gap_m': b['longitudinal_m']-a['longitudinal_m']-a['projected_half_length_m']-b['projected_half_length_m'],
                'lateral_difference_m': b['lateral_m']-a['lateral_m']})
    return {'frame': 'compiled_route', 'longitudinal_positive': 'ahead_of_ego',
        'lateral_definition': 'dot(displacement, [-sin(route_yaw), cos(route_yaw)])',
        'ego_relative': ego_relative, 'background_pairs': pairs,
        'note': '净距是包围框路线投影近似；空间重叠或接近不等于已碰撞。'}


def validate_response(response, actor_ids):
    if not isinstance(response,dict) or 'reason' not in response or 'commands' not in response:
        raise ValueError('周期输出仅允许 reason/commands')
    # Models sometimes add harmless top-level metadata. It carries no command authority, so
    # drop it instead of discarding a paid response; the raw output stays archived in
    # requests/NNN/output.json. Anything inside commands is still validated strictly.
    extra=sorted(set(response)-{'reason','commands'})
    response={'reason':response['reason'],'commands':response['commands']}
    if not isinstance(response['reason'],str) or not 1<=len(response['reason'])<=1500:
        raise ValueError('缺少有限长度的指标决策理由')
    commands=response['commands']
    if not isinstance(commands,list) or len(commands)!=len(actor_ids):
        raise ValueError('每周期必须明确指定全部背景车')
    seen=set()
    for c in commands:
        if not isinstance(c,dict) or set(c)!={'actor','action'} or c['actor'] not in actor_ids or c['actor'] in seen:
            raise ValueError('背景车越权/重复/字段错误')
        seen.add(c['actor']); a=c['action']
        if not isinstance(a,dict): raise ValueError('action 必须是对象')
        if a.get('type') in ('keep','hold') and set(a)=={'type'}:continue
        if a.get('type')=='brake' and set(a)=={'type','value'}:number(a['value'],0.2,1)
        elif a.get('type')=='follow' and set(a)=={'type','speed_mps'}:number(a['speed_mps'],0.5,7)
        elif a.get('type')=='merge' and set(a)=={'type','speed_mps'}:number(a['speed_mps'],0.5,7)
        else:raise ValueError('仅支持 keep/hold/brake/follow/merge；不能安排未来命令')
    cleaned=copy.deepcopy(response)
    return cleaned


def validate_periodic(case):
    p=case['periodic']
    fields={'schema','interval_s','duration_s','metric_config','smoothing','reference_state','decisions','complete'}
    if p.get('schema') in ('carla-periodic-control-v2','carla-periodic-control-v3'):
        fields|={'controller','physics','start_mode'}
        if p.get('controller')!=CONTROLLER_V2 or p.get('physics')!=PHYSICS_V2 or p.get('start_mode') not in ('stopped','events_complete'):
            raise ValueError('v2控制/物理/接管配置不匹配')
    if p.get('schema')=='carla-periodic-control-v3':
        fields|={'guard','schedule','gate'}
        if p.get('guard')!=GUARD_V3 or p.get('schedule')!=SCHEDULE_V3 or p.get('gate')!=GATE_V3:
            raise ValueError('v3防撞/时钟/门控配置不匹配')
    if 'rss' in p:
        # Optional so v3 cases recorded before the RSS criterion still validate.
        fields|={'rss'}
        if p['rss']!=RSS_V1:
            raise ValueError('RSS 假设参数必须显式声明且不可静默修改')
    if set(p)!=fields or p['schema'] not in ('carla-periodic-control-v1','carla-periodic-control-v2','carla-periodic-control-v3'):
        raise ValueError('周期配置字段不匹配')
    number(p['interval_s'],0.5,2); number(p['duration_s'],2,30)
    if p['interval_s'] not in (0.5,1.0,2.0) or abs(p['duration_s']/case['dt']-round(p['duration_s']/case['dt']))>1e-6:
        raise ValueError('周期为0.5/1/2秒；时长须对齐仿真步')
    if p['metric_config']!=CONFIG or p['smoothing']!=SMOOTHING or type(p['complete']) is not bool:
        raise ValueError('首版指标/控制配置固定')
    if 'continuation' in case or not 2<=len(case['actors'])<=4 or case['recipe']['family'] not in PERIODIC_FAMILIES or case.get('npc_safety',{}).get('mode')!='avoid_background_collisions':
        raise ValueError('周期接口要求 2..4 辆背景车、已支持的交互族，并开启背景避碰')
    if not isinstance(p['decisions'],list):raise ValueError('decisions 须为列表')
    if case['recipe']['family'] in EVENTS_COMPLETE_FAMILIES and p.get('start_mode')!='events_complete':
        raise ValueError(f"{case['recipe']['family']} 必须以 events_complete 模式接管")
    if not p['complete']:
        if p['decisions'] or p['reference_state'] is not None:raise ValueError('待运行场景不得混入未完成决策流')
        return p
    if not isinstance(p['reference_state'],dict) or not p['decisions']:raise ValueError('完整案例缺少参考点和决策')
    expected=math.ceil(p['duration_s']/p['interval_s'])
    if len(p['decisions'])>expected:raise ValueError('决策流超出预算')
    ids={a['id'] for a in case['actors']}
    if {e['actor'] for e in case['events']}!=ids:raise ValueError('前缀必须包含每辆背景车的事件')
    if set(p['reference_state']['vehicles'])!=ids|{'ego'}:raise ValueError('参考状态角色缺失')
    for i,d in enumerate(p['decisions']):
        if d['index']!=i or d['offset_steps']!=i*round(p['interval_s']/case['dt']) or set(d['state']['vehicles'])!=ids|{'ego'}:
            raise ValueError('决策序列重复、缺失或时刻错误')
        validate_response(d['response'],ids)
    return p


class JointActions:
    def __init__(self, initial, states):
        self.active=copy.deepcopy(initial); self.log=[]
        self.speeds={aid:states[aid]['speed_mps'] for aid in initial}

    def apply(self,response,time_s):
        driving=('follow','merge')
        for c in response['commands']:
            aid,a=c['actor'],c['action']
            if a['type']=='keep' or a==self.active[aid]:
                self.log.append({'time_s':time_s,'actor':aid,'state':'maintained'});continue
            self.log.append({'time_s':time_s,'actor':aid,'state':'replaced','previous':self.active[aid],'action':a})
            if a['type'] in driving and self.active[aid]['type'] not in driving:
                self.speeds.pop(aid,None)  # Restart from measured speed after a brake/hold phase.
            self.active[aid]=copy.deepcopy(a)

    def speed_target(self,aid,actual,dt):
        a=self.active[aid]
        if a['type'] not in ('follow','merge'):
            self.speeds[aid]=actual;return 0.0
        previous=self.speeds.get(aid,actual); target=a['speed_mps']
        target=max(previous-SMOOTHING['drive_target_decel_mps2']*dt,min(target,previous+SMOOTHING['drive_target_accel_mps2']*dt))
        self.speeds[aid]=target;return target


class PeriodicSession:
    def __init__(self,config,dt,reference,initial,states,hook=None):
        self.config,self.dt,self.reference,self.hook=config,dt,reference,hook
        self.actions=JointActions(initial,states);self.records=[]
        self.interval_steps=round(config['interval_s']/dt);self.last_offset=None
        # Absolute decision clock: replaying a saved stream must decide at the stored
        # times, not at whatever frame this run's stop gate happened to fire.
        self.schedule_time=round(reference['time_s'],4)

    def due(self,offset):
        return offset>=0 and offset%self.interval_steps==0 and offset*self.dt<self.config['duration_s']-1e-6

    def decide(self,offset,state,metrics,freeze_stamp):
        index=offset//self.interval_steps
        if self.last_offset==offset:raise ValueError('同一帧重复决策')
        if not self.due(offset):raise ValueError('非周期决策帧')
        payload={'schema':'periodic-observation-v1','index':index,'time_s':state['time_s'],
            'remaining_s':round(self.config['duration_s']-offset*self.dt,4), 'state':state,
            'active_actions':copy.deepcopy(self.actions.active),'metrics':metrics,
            'recent_decisions':[{'index':d['index'],'reason':d['response']['reason'],'commands':d['response']['commands']} for d in self.records[-2:]]}
        before=freeze_stamp()
        if self.hook:
            response=self.hook(payload)
        else:
            if index>=len(self.config['decisions']):raise ValueError('重放决策流提前耗尽')
            expected=self.config['decisions'][index]
            comparison=compare_states(expected['state'],state,LIMITS)
            if not comparison['within_tolerance']:raise ValueError('周期重放状态超出容差')
            response=expected['response']
        after=freeze_stamp()
        if before!=after:raise RuntimeError('模型思考期间仿真帧/时间改变，存在其他tick客户端')
        response=validate_response(response,set(self.actions.active))
        self.actions.apply(response,state['time_s'])
        record={'index':index,'offset_steps':offset,'state':copy.deepcopy(state),'response':response,
                'pause':{'before':before,'after':after,'simulation_unchanged':True},
                'comparison':comparison if not self.hook else None,'input_hash':None}
        from .suite_domain import canonical_hash
        record['input_hash']=canonical_hash(payload)
        self.records.append(record);self.last_offset=offset
        return record
