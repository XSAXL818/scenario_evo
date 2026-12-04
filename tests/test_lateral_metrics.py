import math
import unittest

from scenario_evo.performance import LATERAL_V1, PerformanceMonitor, box_overlap_ttc


def conflict(longitudinal, lateral, closing, half_length=2.4, half_width=1.8, gap=None):
    return {"longitudinal_m": longitudinal, "lateral_m": lateral, "closing_speed_mps": closing,
            "bumper_gap_m": longitudinal - 2*half_length if gap is None else gap,
            "combined_half_width_m": half_width, "projected_half_length_m": half_length}


class BoxOverlapTtcTests(unittest.TestCase):
    def test_closes_to_first_overlap_not_to_bumper_contact(self):
        # 10 m centre distance, 2.4 m half length => 7.6 m of travel before boxes touch.
        self.assertAlmostEqual(box_overlap_ttc(10.0, 0.0, 2.0, 2.4, 1.8), 3.8)

    def test_already_overlapping_is_zero(self):
        self.assertEqual(box_overlap_ttc(1.0, 0.0, 5.0, 2.4, 1.8), 0.0)

    def test_laterally_clear_car_yields_no_prediction(self):
        self.assertIsNone(box_overlap_ttc(10.0, 3.0, 2.0, 2.4, 1.8))

    def test_not_closing_yields_no_prediction(self):
        self.assertIsNone(box_overlap_ttc(10.0, 0.0, 0.0, 2.4, 1.8))
        self.assertIsNone(box_overlap_ttc(10.0, 0.0, -1.0, 2.4, 1.8))

    def test_missing_extents_are_not_invented(self):
        self.assertIsNone(box_overlap_ttc(10.0, 0.0, 2.0, None, 1.8))
        self.assertIsNone(box_overlap_ttc(None, 0.0, 2.0, 2.4, 1.8))

    def test_lateral_width_admits_a_car_the_corridor_model_ignores(self):
        # 3.0 m lateral: outside the 1.8 m combined half width, so still no overlap for a wide
        # margin, but a tighter width does predict it -- the corridor test would never fire.
        self.assertIsNone(box_overlap_ttc(10.0, 3.0, 2.0, 2.4, 1.8))
        self.assertIsNotNone(box_overlap_ttc(10.0, 3.0, 2.0, 2.4, 3.2))


class LateralMetricTests(unittest.TestCase):
    def make(self):
        return PerformanceMonitor(0.05, rss=None, lateral=None)

    def test_lateral_accel_follows_yaw_rate(self):
        monitor = self.make()
        speed = 10.0
        # 9 deg per 0.05 s = 10*pi rad/s ... a_lat = v*omega = 10 * (0.15708/0.05) ~ 31.4 m/s^2
        monitor.sample(0.00, 0.0, {}, ego_speed_mps=speed, ego_yaw_deg=0.0)
        item = monitor.sample(0.05, 0.0, {}, ego_speed_mps=speed, ego_yaw_deg=9.0)
        expected = speed * math.radians(9.0) / 0.05
        self.assertAlmostEqual(item["lat_accel_mps2"], expected, places=4)
        self.assertTrue(item["lat_accel_exceeded"])

    def test_straight_driving_stays_below_the_threshold(self):
        monitor = self.make()
        monitor.sample(0.00, 0.0, {}, ego_speed_mps=8.0, ego_yaw_deg=0.0)
        item = monitor.sample(0.05, 0.0, {}, ego_speed_mps=8.0, ego_yaw_deg=0.0)
        self.assertAlmostEqual(item["lat_accel_mps2"], 0.0)
        self.assertFalse(item["lat_accel_exceeded"])

    def test_yaw_wraps_across_the_seam_without_a_spike(self):
        monitor = self.make()
        monitor.sample(0.00, 0.0, {}, ego_speed_mps=5.0, ego_yaw_deg=179.0)
        item = monitor.sample(0.05, 0.0, {}, ego_speed_mps=5.0, ego_yaw_deg=-179.0)
        # A 2 deg change, not a 358 deg jump.
        self.assertAlmostEqual(item["lat_accel_mps2"], 5.0 * math.radians(2.0) / 0.05, places=4)

    def test_no_yaw_means_no_lateral_value(self):
        monitor = self.make()
        monitor.sample(0.00, 0.0, {}, ego_speed_mps=5.0)
        item = monitor.sample(0.05, 0.0, {}, ego_speed_mps=5.0)
        self.assertIsNone(item["lat_accel_mps2"])
        self.assertFalse(item["lat_accel_exceeded"])

    def test_summary_reports_lateral_and_box_ttc_blocks(self):
        monitor = self.make()
        for step in range(4):
            monitor.sample(step*0.05, 0.0, {"a": conflict(12.0, 0.0, 2.0)},
                           ego_speed_mps=8.0, ego_yaw_deg=1.0*step)
        summary = monitor.summary()
        self.assertIsNotNone(summary["safety"]["min_box_ttc_s"])
        self.assertIn("lateral_assumptions", summary["comfort"])
        self.assertEqual(summary["comfort"]["lateral_assumptions"], LATERAL_V1)
        self.assertIsNotNone(summary["comfort"]["max_abs_lat_accel_mps2"])


if __name__ == "__main__":
    unittest.main()
