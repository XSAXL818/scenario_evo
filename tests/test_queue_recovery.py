import copy
import unittest

from scenario_evo.queue_recovery import evaluate_recovery, evaluate_queue_cycles


def fixture(front_pos, ego_pos=lambda t: 0.0, ego_speed=lambda t: 0.0, length=4):
    case = {'schema': 'carla-test-case-v2', 'id': 'one', 'content_hash': 'x', 'policy': {}, 'recipe': {'family': 'brake_then_merge'},
            'continuation': {'duration_s': length}, 'dt': 0.05, 'traffic_lights': 'fixed_green_for_isolated_interaction',
            'route': [{'x': 0, 'y': 0, 'yaw': 0}, {'x': 150, 'y': 0, 'yaw': 0}],
            'npc_safety': {'mode': 'avoid_background_collisions'}, 'actors': [{'id': 'lead'}, {'id': 'near'}]}
    r = {'case_id': 'one', 'content_hash': 'x', 'policy': {}, 'valid': True, 'any_collision': False, 'route_complete': False,
         'simulated_time_s': length, 'branching': {'decision_state': {'time_s': 0}, 'prefix_comparison': {'within_tolerance': True}}, 'trace': []}
    for i in range(round(length/0.05)+1):
        t = i/20
        ego = ego_pos(t)
        row = {'time_s': t, 'ego_speed_mps': ego_speed(t), 'lateral_offset_m': 0, 'progress_m': ego, 'actors': {}}
        for name, x in [('near', 10+front_pos(t)), ('lead', 20+t)]:
            row['actors'][name] = {'route_lateral_m': 0, 'longitudinal_m': x-ego, 'speed_mps': 0,
                                   'clearance_proxy_m': x-ego-4.5}
        r['trace'].append(row)
    return case, r


class QueueRecoveryTests(unittest.TestCase):
    def test_pair_restops_reanchor_before_next_release_and_do_not_merge_waits(self):
        def near(t):
            return min(t, 2) + max(0, t-4)
        case,r = fixture(near, length=6)
        for row in r['trace']:
            t = row['time_s']
            row['actors']['near']['speed_mps'] = 1 if 0<t<2 or t>=4 else 0
        cycles = evaluate_queue_cycles(case,r)
        self.assertEqual(cycles['status'], 'observed')
        self.assertEqual(cycles['confirmed_pair_restops'], 1)
        self.assertEqual([c['anchor_s'] for c in cycles['cycles']], [0,3])
        self.assertEqual(cycles['cycles'][0]['end_s'], 2)
        self.assertEqual(cycles['cycles'][1]['assessment']['release']['onset_s'], 5)
        self.assertFalse(cycles['review_candidate'])
        self.assertEqual(len(cycles['nearest_motion_bouts']), 2)

    def test_static_nearest_car_cannot_reopen_with_leftover_distance_from_prior_cycle(self):
        case,r = fixture(lambda t: min(t,2), length=6)
        for row in r['trace']:
            row['actors']['near']['speed_mps'] = 1 if 0<row['time_s']<2 else 0
        cycles = evaluate_queue_cycles(case,r)
        self.assertEqual(cycles['cycles'][1]['assessment']['status'],'no_opening_observed')
        self.assertFalse(cycles['review_candidate'])
        first = evaluate_recovery(case,r)
        self.assertEqual(first['schema'],'queue-recovery-v2')
        self.assertTrue(first['unsegmented_review_candidate'])
        self.assertFalse(first['review_candidate'])
        self.assertEqual(first['status'],'no_restart_before_pair_stop')
        r['trace'].pop()
        cycles = evaluate_queue_cycles(case,r)
        self.assertEqual(cycles['status'], 'insufficient_evidence')
        self.assertEqual(cycles['cycles'], [])

    def test_only_nearest_leader_matters_including_ego_rolling_back(self):
        case, r = fixture(lambda t: 0, lambda t: -t/2, lambda t: 0 if not t else 0.5)
        a = evaluate_recovery(case, r)
        self.assertEqual(a['status'], 'no_opening_observed')
        self.assertIsNone(a['ego_start'])

    def test_delayed_restart_keeps_review_time_and_two_latency_origins(self):
        case, r = fixture(lambda t: 2*t, lambda t: max(0,t-3.4), lambda t: float(t>=3.4))
        a = evaluate_recovery(case, r)
        self.assertEqual(a['release']['onset_s'], 0.5)
        self.assertEqual(a['release']['confirmed_s'], 1)
        self.assertEqual(a['review_gate_time_s'], 3)
        self.assertEqual(a['latency_from_onset_s'], 2.9)
        self.assertEqual(a['latency_from_confirmation_s'], 2.4)
        self.assertIsNone(a['failure_claim'])

    def test_start_during_confirmation_is_not_clamped_to_zero(self):
        a = evaluate_recovery(*fixture(lambda t: 2*t, lambda t: max(0,t-0.7), lambda t: float(t>=0.7)))
        self.assertEqual(a['latency_from_confirmation_s'], -0.3)
        self.assertFalse(a['review_candidate'])

    def test_short_observation_and_creep_are_not_stationary_review_candidates(self):
        short = evaluate_recovery(*fixture(lambda t: 2*t, length=1.5))
        self.assertEqual(short['status'], 'no_restart_by_trace_end')
        self.assertIsNone(short['latency_from_onset_s'])
        self.assertFalse(short['review_candidate'])
        creep = evaluate_recovery(*fixture(lambda t: 2*t, lambda t: t*0.2, lambda t: 0.2))
        self.assertFalse(creep['review_candidate'])

    def test_reblock_breaks_the_exposure_clock(self):
        a = evaluate_recovery(*fixture(lambda t: 1.5 if 0.5<=t<=1.5 or t>=2.5 else 0))
        self.assertEqual(a['confirmed_openings'], 2)
        self.assertEqual(a['status'], 'opening_closed_before_restart')
        self.assertFalse(a['review_candidate'])
        pulse = evaluate_recovery(*fixture(lambda t: 2 if 0.5<=t<=0.75 else 0))
        self.assertEqual(pulse['status'], 'opening_unconfirmed')

    def test_invalid_geometry_collision_mismatch_and_missing_samples_abstain(self):
        case, base = fixture(lambda t: 2*t)
        for edit in (lambda r: r['trace'].pop(30), lambda r: r['trace'].pop(),
                     lambda r: r['trace'][20]['actors'].pop('near'),
                     lambda r: r['trace'][20]['actors']['near'].update(route_lateral_m=2.5),
                     lambda r: r.update(any_collision=True), lambda r: r.update(content_hash='different'),
                     lambda r: r['branching']['prefix_comparison'].update(within_tolerance=False)):
            r = copy.deepcopy(base)
            edit(r)
            a = evaluate_recovery(case, r)
            self.assertEqual(a['status'], 'insufficient_evidence')
            self.assertFalse(a['review_candidate'])
        case['route'][-1]['yaw'] = 30
        self.assertEqual(evaluate_recovery(case, base)['reason'], 'route_not_straight')
