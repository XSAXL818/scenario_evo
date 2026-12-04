import unittest

from scenario_evo.criteria import (AVOIDABILITY_V1, avoidability, ego_speed_for_rss_distance,
                                   required_deceleration_mps2)
from scenario_evo.performance import RSS_V1, rss_safe_distance


def frame(time_s, ego_speed, gap, closing, lateral=0.0, width=4.0):
    return {"time_s": time_s, "ego_speed_mps": ego_speed,
            "actors": {"front": {"longitudinal_m": gap + 4.0, "lateral_m": lateral,
                                 "combined_half_width_m": width,
                                 "bumper_gap_m": gap, "closing_speed_mps": closing}}}


class RequiredDecelerationTests(unittest.TestCase):
    def test_zero_when_the_gap_still_fits_the_safe_distance(self):
        # A 60 m gap at 5 m/s is far beyond the RSS requirement, so nothing is needed.
        self.assertEqual(required_deceleration_mps2(60.0, 5.0, 0.0), 0.0)

    def test_matches_the_inverse_of_the_safe_distance(self):
        gap, v_front = 8.0, 1.0
        needed = required_deceleration_mps2(gap, 6.0, v_front)
        self.assertGreater(needed, 0.0)
        # Braking at exactly that rate for rho seconds puts the ego at the boundary.
        boundary = 6.0 - needed * RSS_V1["reaction_time_s"]
        self.assertAlmostEqual(rss_safe_distance(boundary, v_front), gap, places=6)

    def test_deeper_violations_require_more_braking(self):
        shallow = required_deceleration_mps2(20.0, 6.0, 1.0)
        deep = required_deceleration_mps2(5.0, 6.0, 1.0)
        self.assertGreater(deep, shallow)

    def test_safe_speed_inverse_is_monotone_in_gap(self):
        small = ego_speed_for_rss_distance(5.0, 1.0)
        large = ego_speed_for_rss_distance(40.0, 1.0)
        self.assertLess(small, large)
        self.assertGreater(large, 10.0)

    def test_overlap_is_infinite_and_missing_gap_is_none(self):
        self.assertEqual(required_deceleration_mps2(0.0, 5.0, 0.0), float("inf"))
        self.assertIsNone(required_deceleration_mps2(None, 5.0, 0.0))


class AvoidabilityClassificationTests(unittest.TestCase):
    def test_conflict_within_braking_authority_is_avoidable(self):
        rows = [frame(i * 0.05, 6.0, 8.0, 5.0) for i in range(10)]
        report = avoidability(rows, 0.0)
        self.assertGreater(report["violation_frames"], 0)
        self.assertGreater(report["avoidable_violation_frames"], 0)
        self.assertAlmostEqual(report["unavoidable_violation_exposure_s"], 0.0)
        self.assertLess(report["worst_avoidable_margin_m"], 0)

    def test_conflict_beyond_braking_authority_is_unavoidable(self):
        # Force a huge required deceleration by declaring a tiny braking capability.
        rows = [frame(i * 0.05, 20.0, 12.0, 19.0) for i in range(10)]
        report = avoidability(rows, 0.0, config={"ego_max_brake_mps2": 0.5,
                                                  "note": "test-only"})
        self.assertGreater(report["unavoidable_violation_frames"], 0)
        self.assertEqual(report["avoidable_violation_frames"], 0)
        self.assertLess(report["worst_unavoidable_margin_m"], 0)

    def test_no_violation_reports_zero_frames(self):
        rows = [frame(i * 0.05, 3.0, 80.0, 0.2) for i in range(10)]
        report = avoidability(rows, 0.0)
        self.assertEqual(report["violation_frames"], 0)
        self.assertIsNone(report["worst_avoidable_margin_m"])
        self.assertEqual(report["avoidable_violation_exposure_s"], 0.0)

    def test_actors_outside_the_corridor_are_ignored(self):
        inside = avoidability([frame(0.0, 6.0, 8.0, 5.0)], 0.0)
        outside = avoidability([frame(0.0, 6.0, 8.0, 5.0, lateral=9.0)], 0.0)
        self.assertGreater(inside["violation_frames"], 0)
        self.assertEqual(outside["violation_frames"], 0)

    def test_window_and_missing_samples_are_explicit(self):
        rows = [frame(0.0, 6.0, 8.0, 5.0), frame(5.0, 6.0, 8.0, 5.0)]
        self.assertEqual(avoidability(rows, 4.0)["violation_frames"], 1)
        self.assertEqual(avoidability([], 0.0)["status"], "no_samples")
        self.assertEqual(AVOIDABILITY_V1["ego_max_brake_mps2"], 8.0)


if __name__ == "__main__":
    unittest.main()
