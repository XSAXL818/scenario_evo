import unittest

from scenario_evo.criteria import CRITERIA_V1, SEVERITY_ORDER, STAGNATION_V1, evaluate, stagnation
from scenario_evo.performance import RSS_V1, PerformanceMonitor, rss_safe_distance


def summary(safety=None, comfort=None, start=0.0, end=8.0, duration=8.0):
    return {'schema': 'longitudinal-performance-v1', 'start_s': start, 'end_s': end,
            'observed_duration_s': duration, 'safety': safety or {}, 'comfort': comfort or {}}


class RssDistanceTests(unittest.TestCase):
    def test_safe_distance_uses_the_declared_reference_formula(self):
        # v_e=10, v_f=10, rho=1, a=4, b_e=b_f=4:
        # 10*1 + 4*1/2 + (10+4)^2/(2*4) - 10^2/(2*4) = 10 + 2 + 24.5 - 12.5 = 24
        self.assertAlmostEqual(rss_safe_distance(10.0, 10.0), 24.0)
        # Faster ego and slower front must require more room.
        self.assertGreater(rss_safe_distance(15.0, 5.0), rss_safe_distance(10.0, 10.0))
        # Equal-speed distance is positive: RSS keeps a time and braking reserve.
        self.assertGreater(rss_safe_distance(0.0, 0.0), 0.0)

    def test_safe_distance_is_monotone_in_front_speed_and_stays_finite(self):
        slow = rss_safe_distance(10.0, 0.0)
        fast = rss_safe_distance(10.0, 10.0)
        self.assertGreater(slow, fast)
        self.assertTrue(0.0 <= rss_safe_distance(0.0, 30.0) < 1e9)


class RssSamplingTests(unittest.TestCase):
    def _conflict(self, gap, closing):
        return {'longitudinal_m': gap + 4.0, 'lateral_m': 0.0, 'combined_half_width_m': 4.0,
                'bumper_gap_m': gap, 'closing_speed_mps': closing}

    def test_margin_is_recorded_and_exposure_is_duration_not_frame_count(self):
        monitor = PerformanceMonitor(0.05)
        # Ego at 12 m/s closing on a front car at 12-10=2 m/s with a 5 m gap: far below d_safe.
        for step in range(4):
            monitor.sample(step * 0.05, 0.0, {'a': self._conflict(5.0, 10.0)}, ego_speed_mps=12.0)
        item = monitor.samples[0]
        self.assertIsNotNone(item['min_rss_margin_m'])
        self.assertTrue(item['rss_violated'])
        safety = monitor.summary()['safety']
        self.assertLess(safety['min_rss_margin_m'], 0)
        self.assertAlmostEqual(safety['rss_violation_exposure_s'], 0.15)
        self.assertEqual(safety['rss_assumptions'], RSS_V1)

    def test_without_ego_speed_no_rss_value_is_invented(self):
        monitor = PerformanceMonitor(0.05)
        item = monitor.sample(0.0, 0.0, {'a': self._conflict(5.0, 10.0)})
        self.assertIsNone(item['min_rss_margin_m'])
        self.assertFalse(item['rss_violated'])
        self.assertIsNone(monitor.summary()['safety']['min_rss_margin_m'])

    def test_safe_gap_does_not_violate(self):
        monitor = PerformanceMonitor(0.05)
        item = monitor.sample(0.0, 0.0, {'a': self._conflict(80.0, 0.5)}, ego_speed_mps=10.0)
        self.assertFalse(item['rss_violated'])


class CriteriaTests(unittest.TestCase):
    def test_severity_orders_collision_above_comfort(self):
        verdict = evaluate(summary(
            safety={'any_collision': True, 'min_ttc_s': 3.0, 'min_rss_margin_m': 5.0},
            comfort={'max_abs_jerk_mps3': 50.0, 'jerk_exposure_s': 2.0}))
        self.assertEqual(verdict['severity'], 'collision')
        self.assertEqual(verdict['severity_rank'], SEVERITY_ORDER.index('collision'))

    def test_ttc_outranks_the_distance_envelope(self):
        both = evaluate(summary(safety={'any_collision': False, 'min_ttc_s': 0.8,
                                        'min_rss_margin_m': -1.5}))
        self.assertEqual(both['severity'], 'safety_critical')
        envelope = evaluate(summary(safety={'any_collision': False, 'min_ttc_s': 7.4,
                                            'min_rss_margin_m': -2.6}))
        self.assertEqual(envelope['severity'], 'safety_envelope')
        self.assertEqual(SEVERITY_ORDER.index('safety_envelope'),
                         SEVERITY_ORDER.index('safety_critical') - 1)

    def test_safety_metrics_outrank_comfort_and_are_listed_separately(self):
        verdict = evaluate(summary(
            safety={'any_collision': False, 'min_ttc_s': 0.8, 'min_rss_margin_m': -1.5},
            comfort={'max_abs_jerk_mps3': 50.0, 'jerk_exposure_s': 2.0}))
        self.assertEqual(verdict['severity'], 'safety_critical')
        self.assertIn('ttc', verdict['fired'])
        self.assertIn('rss_margin', verdict['fired'])
        self.assertIn('jerk', verdict['fired'])
        hit = next(h for h in verdict['criteria_hits'] if h['id'] == 'rss_margin')
        self.assertEqual(hit['comparison'], '<')
        self.assertAlmostEqual(hit['value'], -1.5)

    def test_comfort_only_case_is_not_called_a_safety_failure(self):
        verdict = evaluate(summary(
            safety={'any_collision': False, 'min_ttc_s': 20.0, 'min_rss_margin_m': 30.0},
            comfort={'max_abs_jerk_mps3': 73.0, 'jerk_exposure_s': 3.9}))
        self.assertEqual(verdict['severity'], 'comfort')
        self.assertEqual(verdict['fired'], ['jerk'])

    def test_jerk_needs_both_exposure_and_a_peak_above_threshold(self):
        short = evaluate(summary(comfort={'max_abs_jerk_mps3': 9.0, 'jerk_exposure_s': 0.05}))
        self.assertEqual(short['severity'], 'none')
        spiky = evaluate(summary(comfort={'max_abs_jerk_mps3': 3.0, 'jerk_exposure_s': 1.0}))
        self.assertEqual(spiky['severity'], 'none')

    def test_clean_run_and_missing_samples_are_explicit(self):
        clean = evaluate(summary(safety={'any_collision': False, 'min_ttc_s': 30.0,
                                         'min_rss_margin_m': 40.0},
                                 comfort={'max_abs_jerk_mps3': 1.0, 'jerk_exposure_s': 0.0}))
        self.assertEqual(clean['severity'], 'none')
        self.assertEqual(clean['fired'], [])
        self.assertFalse(clean['criteria_hits'][1]['fired'])
        # A missing measurement must stay unknown rather than be read as safe.
        unknown = evaluate(summary(safety={'any_collision': False, 'min_ttc_s': None,
                                          'min_rss_margin_m': None},
                                   comfort={'max_abs_jerk_mps3': 1.0, 'jerk_exposure_s': 0.0}))
        self.assertIsNone(unknown['criteria_hits'][1]['fired'])
        self.assertIsNone(unknown['criteria_hits'][2]['fired'])
        self.assertEqual(unknown['severity'], 'none')
        empty = evaluate({'status': 'no_samples'})
        self.assertEqual(empty['severity'], 'none')
        self.assertEqual(empty['status'], 'no_samples')
        self.assertIs(empty['criteria'], CRITERIA_V1)

    def test_declared_criteria_are_immutable_inputs(self):
        self.assertEqual(CRITERIA_V1['safety']['min_ttc_s'], 1.5)
        self.assertEqual(CRITERIA_V1['comfort']['abs_jerk_mps3'], 4.13)
        custom = {'schema': 'failure-criteria-v1',
                  'safety': {'collision': True, 'min_ttc_s': 3.0, 'min_rss_margin_m': 2.0},
                  'comfort': {'abs_jerk_mps3': 2.0, 'jerk_exposure_s': 0.1}}
        verdict = evaluate(summary(safety={'any_collision': False, 'min_ttc_s': 2.5,
                                          'min_rss_margin_m': 1.0}), custom)
        self.assertEqual(verdict['severity'], 'safety_critical')
        self.assertIs(verdict['criteria'], custom)


class StagnationTests(unittest.TestCase):
    def _row(self, time_s, speed, jerk=None):
        return {'time_s': time_s, 'ego_speed_mps': speed,
                'performance': {'min_longitudinal_ttc_s': None, 'jerk_lon_mps3': jerk}}

    def test_stuck_ego_with_zero_metrics_is_flagged(self):
        rows = [self._row(index * 0.05, 0.0) for index in range(160)]
        report = stagnation(rows, 0.0, 0.0)
        self.assertTrue(report['no_test_pressure'])
        self.assertEqual(report['ego_moving_fraction'], 0.0)
        self.assertEqual(report['zero_metric_fraction'], 1.0)

    def test_progress_alone_prevents_the_flag(self):
        rows = [self._row(index * 0.05, 0.0) for index in range(160)]
        self.assertFalse(stagnation(rows, 0.0, 3.6)['no_test_pressure'])

    def test_movement_alone_prevents_the_flag(self):
        rows = [self._row(index * 0.05, 2.0 if index % 2 else 0.0) for index in range(160)]
        report = stagnation(rows, 0.0, 0.0)
        self.assertFalse(report['no_test_pressure'])
        self.assertAlmostEqual(report['ego_moving_fraction'], 0.5)

    def test_unknown_progress_is_not_read_as_stuck(self):
        rows = [self._row(0.0, 0.0)]
        self.assertIsNone(stagnation(rows, 0.0, None)['no_test_pressure'])
        self.assertEqual(stagnation([], 0.0, 0.0)['status'], 'no_samples')
        self.assertEqual(STAGNATION_V1['min_ego_progress_m'], 1.0)


if __name__ == '__main__':
    unittest.main()