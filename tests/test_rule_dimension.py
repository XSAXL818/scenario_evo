import unittest

from scenario_evo.criteria import RULE_V1, signal_violation


class SignalViolationTests(unittest.TestCase):
    def test_crossing_a_red_line_is_a_violation(self):
        item = signal_violation(72.0, 67.0, True)
        self.assertTrue(item["crossed"])
        self.assertTrue(item["violation"])
        self.assertAlmostEqual(item["overshoot_m"], 5.0)

    def test_crossing_on_green_is_not_a_violation(self):
        item = signal_violation(72.0, 67.0, False)
        self.assertTrue(item["crossed"])
        self.assertFalse(item["violation"])

    def test_stopping_before_the_line_is_not_a_crossing(self):
        item = signal_violation(66.4, 67.0, True)
        self.assertFalse(item["crossed"])
        self.assertFalse(item["violation"])
        self.assertEqual(item["overshoot_m"], 0.0)

    def test_exactly_on_the_line_still_counts_as_not_crossed(self):
        item = signal_violation(67.0, 67.0, True)
        self.assertFalse(item["crossed"])

    def test_missing_measurements_are_not_invented(self):
        self.assertIsNone(signal_violation(None, 67.0, True))
        self.assertIsNone(signal_violation(72.0, None, True))

    def test_rule_spec_is_declared(self):
        self.assertGreater(RULE_V1["lateral_tolerance_m"], 0)
        self.assertIn("note", RULE_V1)


if __name__ == "__main__":
    unittest.main()
