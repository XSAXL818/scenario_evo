import unittest

from scenario_evo.criteria import PASSAGE_V1, passage_opportunity


def frame(time_s, ego_speed, gap=None, closing=0.0, lateral=0.0, width=1.8, longitudinal=None):
    actors = {}
    if gap is not None:
        actors["front"] = {"longitudinal_m": gap + 4.0 if longitudinal is None else longitudinal,
                           "lateral_m": lateral, "combined_half_width_m": width,
                           "bumper_gap_m": gap, "closing_speed_mps": closing}
    return {"time_s": time_s, "ego_speed_mps": ego_speed, "actors": actors}


class PassageOpportunityTests(unittest.TestCase):
    def test_clear_road_is_free_flow(self):
        rows = [frame(i * 0.05, 5.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertEqual(report["verdict"], "free_flow")
        self.assertAlmostEqual(report["opportunity_fraction"], 1.0)
        self.assertAlmostEqual(report["missed_opportunity_exposure_s"], 0.0)

    def test_stationary_ego_with_room_to_move_is_missed_opportunity(self):
        # 30 m to a stopped car: the envelope allows well over 2 m/s, so the ego had room.
        rows = [frame(i * 0.05, 0.0, gap=30.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertEqual(report["verdict"], "missed_opportunities")
        self.assertGreater(report["missed_opportunity_exposure_s"], 0.5)
        self.assertAlmostEqual(report["unavoidable_block_exposure_s"], 0.0)

    def test_stationary_ego_inside_the_envelope_limit_is_blocked(self):
        # 1 m to a stopped car: allowed speed stays under the 2 m/s progress threshold.
        rows = [frame(i * 0.05, 0.0, gap=1.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertEqual(report["verdict"], "blocked_without_alternative")
        self.assertGreater(report["unavoidable_block_exposure_s"], 0.5)
        self.assertAlmostEqual(report["missed_opportunity_exposure_s"], 0.0)

    def test_moving_ego_with_room_is_not_counted_as_a_miss(self):
        rows = [frame(i * 0.05, 4.0, gap=25.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertAlmostEqual(report["missed_opportunity_exposure_s"], 0.0)

    def test_actor_outside_the_corridor_does_not_block(self):
        rows = [frame(i * 0.05, 0.0, gap=1.0, lateral=6.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertEqual(report["verdict"], "missed_opportunities")

    def test_window_and_empty_input_are_explicit(self):
        rows = [frame(0.0, 0.0, gap=30.0), frame(0.05, 0.0, gap=30.0)]
        self.assertEqual(passage_opportunity(rows, 1.0)["status"], "no_samples")
        self.assertEqual(passage_opportunity([], 0.0)["status"], "no_samples")
        self.assertIn("min_progress_speed_mps", PASSAGE_V1)

    def test_verdict_uses_the_missed_threshold(self):
        # A single stagnant-but-free frame stays below the 0.5 s threshold.
        rows = [frame(0.0, 0.0, gap=30.0)] + [frame(0.05 + i * 0.05, 4.0, gap=30.0) for i in range(40)]
        report = passage_opportunity(rows, 0.0)
        self.assertNotEqual(report["verdict"], "missed_opportunities")


if __name__ == "__main__":
    unittest.main()
