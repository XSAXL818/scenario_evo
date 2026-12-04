import copy
import io
import json
import os
import unittest
from unittest.mock import patch
from scenario_evo.performance import PerformanceMonitor
from scenario_evo.periodic import (PeriodicSession,validate_response,JointActions,traffic_context,
    guard_escalation,GUARD_V3)
from scenario_evo.branching import StopGate


class V3ReproducibilityTests(unittest.TestCase):
    """The v2 guard cliff and run-anchored clock were measured divergence amplifiers."""

    def test_guard_escalation_is_continuous_and_saturating(self):
        self.assertEqual(guard_escalation(-0.2,GUARD_V3),0)
        self.assertEqual(guard_escalation(0,GUARD_V3),0)
        # No jump at the overshoot where v2 switched straight to a 0.85 brake.
        below=guard_escalation(0.099,GUARD_V3);above=guard_escalation(0.101,GUARD_V3)
        self.assertLess(above-below,0.02)
        self.assertAlmostEqual(guard_escalation(GUARD_V3['full_brake_overshoot_mps'],GUARD_V3),GUARD_V3['max_brake'])
        self.assertAlmostEqual(guard_escalation(5,GUARD_V3),GUARD_V3['max_brake'])
        ramp=[guard_escalation(step/100,GUARD_V3) for step in range(101)]
        self.assertEqual(ramp,sorted(ramp))

    def test_hysteresis_keeps_dwell_through_a_speed_blip(self):
        states={'lead':{'speed_mps':0.0}}
        legacy=StopGate()
        self.assertFalse(legacy.ready(0.0,0.0,states,True))
        self.assertTrue(legacy.ready(1.0,0.0,states,True))
        # v2 semantics: one frame above the single threshold restarts the dwell.
        self.assertFalse(legacy.ready(1.05,0.40,states,True))
        self.assertFalse(legacy.ready(2.0,0.0,states,True))
        robust=StopGate(enter_speed=0.35,leave_speed=0.5)
        self.assertFalse(robust.ready(0.0,0.0,states,True))
        # A blip inside the hysteresis band must not restart the dwell clock.
        self.assertTrue(robust.ready(1.0,0.40,states,True))
        self.assertFalse(StopGate(enter_speed=0.35,leave_speed=0.5).ready(0.0,0.6,states,True))

    def test_session_clock_is_the_reference_time_not_the_fork_time(self):
        reference={'time_s':9.0,'vehicles':{'lead':{'x':0,'y':0,'speed_mps':0,'yaw_deg':0}}}
        config={'duration_s':3,'interval_s':1,'decisions':[]}
        session=PeriodicSession(config,.05,reference,{'lead':{'type':'hold'}},{'lead':{'speed_mps':0}})
        self.assertEqual(session.schedule_time,9.0)
        # Offsets are taken from the stored clock, so the same absolute frame always decides.
        self.assertTrue(session.due(round((10.0-9.0)/.05)))
        self.assertFalse(session.due(round((10.0-8.6)/.05)))


class PeriodicTests(unittest.TestCase):
    def test_traffic_context_uses_measured_order_not_role_names(self):
        common={'lateral_m':0,'bumper_gap_m':10,'closing_speed_mps':1,
                'combined_half_width_m':2,'projected_half_length_m':2}
        context=traffic_context({'lead':{**common,'longitudinal_m':8},'merging':{**common,'longitudinal_m':15}})
        pair=context['background_pairs'][0]
        self.assertEqual((pair['rear'],pair['front']),('lead','merging'))
        self.assertEqual(pair['projected_bumper_gap_m'],3)
        self.assertEqual(context['ego_relative']['merging']['longitudinal_m'],15)

    def test_joint_permission_and_no_future_schedules(self):
        r={'reason':'实测反馈','commands':[{'actor':'lead','action':{'type':'hold'}},{'actor':'merging','action':{'type':'follow','speed_mps':2}}]}
        validate_response(r,{'lead','merging'})
        # Extra top-level metadata carries no command authority and must not waste a paid call.
        cleaned=validate_response({**r,'confidence':0.8,'note':'extra'},{'lead','merging'})
        self.assertEqual(set(cleaned),{'reason','commands'})
        # Anything that could change the executed action is still rejected.
        for edit in (lambda p:p['commands'][0].update(actor='ego'),lambda p:p['commands'][0].update(after_s=5),
                     lambda p:p['commands'][1]['action'].update(speed_mps=True),lambda p:p['commands'].pop(),
                     lambda p:p['commands'][0]['action'].update(extra=1)):
            p=copy.deepcopy(r);edit(p)
            with self.assertRaises(ValueError):validate_response(p,{'lead','merging'})
        with self.assertRaises(ValueError):validate_response({'commands':[]},{'lead','merging'})

    def test_period_boundaries_and_freeze_guard(self):
        config={'duration_s':2,'interval_s':1,'decisions':[]}
        state={'time_s':0,'vehicles':{'lead':{'x':0,'y':0,'speed_mps':0,'yaw_deg':0}}}
        hook=lambda payload:{'reason':'最近指标','commands':[{'actor':'lead','action':{'type':'keep'}}]}
        session=PeriodicSession(config,.05,state,{'lead':{'type':'hold'}},{'lead':{'speed_mps':0}},hook)
        self.assertTrue(session.due(0));self.assertTrue(session.due(20));self.assertFalse(session.due(40));self.assertFalse(session.due(1))
        record=session.decide(0,state,{},lambda:{'frame':3,'elapsed_seconds':.15})
        self.assertTrue(record['pause']['simulation_unchanged'])
        with self.assertRaises(ValueError):session.decide(0,state,{},lambda:3)
        stamps=iter([{'frame':3},{'frame':4}])
        with self.assertRaises(RuntimeError):session.decide(20,state,{},lambda:next(stamps))

    def test_replay_state_mismatch_and_speed_slew(self):
        state={'time_s':0,'vehicles':{'lead':{'x':0,'y':0,'speed_mps':0,'yaw_deg':0}}}
        response={'reason':'保存的命令','commands':[{'actor':'lead','action':{'type':'follow','speed_mps':5}}]}
        config={'duration_s':2,'interval_s':1,'decisions':[{'state':state,'response':response}]}
        session=PeriodicSession(config,.05,state,{'lead':{'type':'hold'}},{'lead':{'speed_mps':0}})
        changed=copy.deepcopy(state);changed['vehicles']['lead']['x']=5
        with self.assertRaises(ValueError):session.decide(0,changed,{},lambda:3)
        session.decide(0,state,{},lambda:3)
        self.assertAlmostEqual(session.actions.speed_target('lead',0,.05),.1)
        session.actions.apply({'commands':[{'actor':'lead','action':{'type':'keep'}}]},1)
        self.assertAlmostEqual(session.actions.speed_target('lead',.1,.05),.2)
        session.actions.apply({'commands':[{'actor':'lead','action':{'type':'hold'}}]},2)
        session.actions.apply(response,3)
        self.assertAlmostEqual(session.actions.speed_target('lead',0,.05),.1)

    def test_compact_provider_config_and_truncated_response_evidence(self):
        from scenario_evo.llm import ChatClient
        response={'choices':[{'finish_reason':'length','message':{'content':''}}],
                  'usage':{'total_tokens':1200,'completion_tokens':1024}}
        def respond(request,timeout):
            body=json.loads(request.data)
            self.assertEqual(body['reasoning_effort'],'none')
            return io.BytesIO(json.dumps(response).encode())
        with patch.dict(os.environ,{'LLM_API_KEY':'test','LLM_MODEL':'deepseek-flash',
                                    'LLM_BASE_URL':'https://api.deepseek.com'}), patch('urllib.request.urlopen',side_effect=respond):
            client=ChatClient()
            self.assertEqual(client.periodic_reasoning(),'none')
            with self.assertRaisesRegex(ValueError,'token 上限'):
                client.ask('periodic_interactor',{},max_tokens=1024,reasoning_effort=client.periodic_reasoning())
            self.assertEqual(client.records[0]['finish_reason'],'length')
            self.assertEqual(client.records[0]['usage']['total_tokens'],1200)
            self.assertEqual(client.records[0]['content_chars'],0)
        with patch.dict(os.environ,{'LLM_API_KEY':'test','LLM_MODEL':'other','LLM_BASE_URL':'https://example.invalid'}):
            client=ChatClient()
            self.assertIsNone(client.periodic_reasoning())
            with self.assertRaises(ValueError):client.periodic_reasoning('none')

    def test_ttc_union_exposure_and_causal_jerk(self):
        m=PerformanceMonitor(.05)
        conflict={'longitudinal_m':10,'lateral_m':0,'combined_half_width_m':2,'bumper_gap_m':5,'closing_speed_mps':5}
        for i in range(5):m.sample(i*.05,i*.05,{'a':conflict,'b':conflict})
        self.assertAlmostEqual(m.summary()['safety']['tet_s'],.2)
        self.assertIsNone(m.samples[2]['jerk_lon_mps3'])
        self.assertAlmostEqual(m.samples[3]['jerk_lon_mps3'],1)
        with self.assertRaises(ValueError):m.sample(1,0,{})
        m.sample(.25,.25,{'a':{**conflict,'closing_speed_mps':-1}})
        self.assertIsNone(m.samples[-1]['min_longitudinal_ttc_s'])
        self.assertLessEqual(m.summary(.1)['safety']['tet_s'],.1+1e-6)
