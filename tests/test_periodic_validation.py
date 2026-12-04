import copy
import json
import unittest
from pathlib import Path
from scenario_evo.performance import PerformanceMonitor
from scenario_evo.periodic import CONTROLLER_V2,PHYSICS_V2,execution_feedback,validate_periodic
from scenario_evo.periodic_validation import compare_runs,diagnose_signal


class PeriodicValidationTests(unittest.TestCase):
    def test_v2_config_has_physics_and_controller_timestep_without_rewriting_v1(self):
        path=Path(__file__).resolve().parents[1]/'outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json'
        case=json.loads(path.read_text(encoding='utf-8'))
        from scenario_evo.performance import CONFIG
        from scenario_evo.periodic import SMOOTHING
        p={'schema':'carla-periodic-control-v1','interval_s':1,'duration_s':2,
           'metric_config':CONFIG,'smoothing':SMOOTHING,'reference_state':None,'decisions':[],'complete':False}
        case['periodic']=copy.deepcopy(p);validate_periodic(case)
        case['periodic'].update(schema='carla-periodic-control-v2',controller=copy.deepcopy(CONTROLLER_V2),
            physics=dict(PHYSICS_V2),start_mode='events_complete')
        validate_periodic(case)
        case['periodic']['controller']['longitudinal']['dt']=.03
        with self.assertRaises(ValueError):validate_periodic(case)
        case['periodic']=p;validate_periodic(case)

    def test_execution_feedback_excludes_current_future_and_counts_distinct_frames(self):
        actor={'actual_speed_mps':1,'requested_speed_mps':4,'slew_speed_mps':3,
               'limited_speed_mps':2,'guard_blocker':{'actor':'front'}}
        rows=[{'time_s':t,'npc_execution':{'a':actor,'b':actor}} for t in (.5,.95,1,1.5)]
        feedback=execution_feedback(rows,1)
        self.assertEqual(feedback['unique_guard_frames'],2)
        self.assertEqual(feedback['end_s'],.95)
        self.assertEqual(feedback['actors']['a']['mean_guard_speed_reduction_mps'],1)
        self.assertEqual(feedback['actors']['a']['mean_drive_target_shortfall_mps'],2)

    def test_identical_paths_do_not_make_unstable_metrics_pass(self):
        def result(jerk):
            return {'valid':True,'any_collision':False,'periodic':{'ego_progress_after_gate_m':5},
                'performance':{'online_phase':{'safety':{},'comfort':{
                    'jerk_exposure_s':1,'rms_jerk_mps3':10,'p95_abs_jerk_mps3':20,'max_abs_jerk_mps3':jerk}}}}
        report=compare_runs([result(30),result(70),result(32)],2)
        self.assertEqual(report['evaluation_status'],'needs_review')
        self.assertFalse(report['comparisons']['max_abs_jerk_mps3']['within_review_limit'])
        self.assertIsNone(report['failure_claim'])
        self.assertEqual(compare_runs([result(30)]*3,2)['evaluation_status'],'stable_in_these_repeats')
        self.assertEqual(compare_runs([result(30),result(30),{'valid':False}],2)['evaluation_status'],'needs_review')

    def test_analytic_signal_and_filter_sensitivity_use_past_samples(self):
        monitor=PerformanceMonitor(.05);rows=[]
        for i in range(12):
            time=i*.05
            rows.append({'time_s':time,'ego_speed_mps':time,'ego_throttle':.1,'ego_brake':0,
                         'performance':monitor.sample(time,1,{})})
        result={'trace':rows,'periodic':{'reference_state':{'time_s':.2}},'performance':{'config':monitor.config}}
        signal=diagnose_signal(result)
        self.assertAlmostEqual(signal['accel_vs_velocity_difference_rmse_mps2'],0)
        self.assertEqual(signal['ego_throttle_brake_switches'],0)
        self.assertEqual(set(signal['filter_sensitivity']),{'3','5','9'})
        self.assertEqual(signal['filter_sensitivity']['3']['rms_jerk_mps3'],0)
        summary=monitor.summary()
        self.assertEqual(summary['comfort']['rms_accel_mps2'],1)
        self.assertEqual(summary['comfort']['p95_abs_jerk_mps3'],0)
