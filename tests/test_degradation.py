import unittest

from scenario_evo.degradation import (DEGRADATION_V1, DIRECTION_UNKNOWN, METRICS,
                                     degradation_vector, verdict)

SCORED = {metric for metric, _direction in METRICS}


def metrics(**overrides):
    base = {"jerk_exposure_fraction": 0.20, "rms_jerk_mps3": 18.0, "ego_progress_m": 10.0}
    base.update(overrides)
    return base


class ScoredMetricSetTests(unittest.TestCase):
    def test_direction_unknown_fields_are_never_scored(self):
        # This is the E1 finding (L1.13): these fields have no defensible direction, so they
        # must not be able to move a verdict.
        for field in DIRECTION_UNKNOWN:
            self.assertNotIn(field, SCORED, f"{field} must not be scored")

    def test_raw_exposure_is_replaced_by_a_window_normalised_form(self):
        self.assertNotIn("jerk_exposure_s", SCORED)
        self.assertIn("jerk_exposure_fraction", SCORED)
        self.assertIn("rms_jerk_mps3", SCORED)

    def test_min_rss_is_reported_but_not_scored(self):
        entry = degradation_vector(metrics(min_rss_margin_m=-40.0), metrics())
        self.assertIsNone(entry["deltas"].get("min_rss_margin_m"))
        self.assertEqual(entry["worse"], 0)


class DegradationDirectionTests(unittest.TestCase):
    def test_identical_runs_have_no_degradation(self):
        entry = degradation_vector(metrics(), metrics())
        self.assertEqual(entry["worse"], 0)
        self.assertEqual(entry["compared"], len(METRICS))
        self.assertTrue(all(value == 0.0 for value in entry["deltas"].values()))

    def test_higher_jerk_fraction_is_worse(self):
        entry = degradation_vector(metrics(jerk_exposure_fraction=0.8), metrics())
        self.assertGreater(entry["deltas"]["jerk_exposure_fraction"], 0)
        self.assertEqual(verdict(entry), "partial_degradation")

    def test_higher_rms_jerk_is_worse(self):
        entry = degradation_vector(metrics(rms_jerk_mps3=30.0), metrics())
        self.assertGreater(entry["deltas"]["rms_jerk_mps3"], 0)

    def test_less_progress_is_worse(self):
        entry = degradation_vector(metrics(ego_progress_m=4.0), metrics())
        self.assertGreater(entry["deltas"]["ego_progress_m"], 0)

    def test_missing_measurements_are_skipped_not_counted(self):
        entry = degradation_vector(metrics(rms_jerk_mps3=None), metrics())
        self.assertIsNone(entry["deltas"]["rms_jerk_mps3"])
        self.assertEqual(entry["compared"], len(METRICS) - 1)
        self.assertEqual(entry["worse"], 0)

    def test_verdict_reports_all_worse_when_every_scored_metric_degrades(self):
        entry = degradation_vector(
            metrics(jerk_exposure_fraction=0.9, rms_jerk_mps3=40.0, ego_progress_m=1.0), metrics())
        self.assertEqual(verdict(entry), "all_scored_metrics_worse")

    def test_uncompared_when_no_scored_metric_is_known(self):
        reference = metrics(jerk_exposure_fraction=None, rms_jerk_mps3=None, ego_progress_m=None)
        entry = degradation_vector(metrics(), reference)
        self.assertEqual(entry["compared"], 0)
        self.assertEqual(verdict(entry), "uncompared")

    def test_spec_declares_its_convention(self):
        self.assertIn("正值恒为对自车更差", DEGRADATION_V1["note"])


if __name__ == "__main__":
    unittest.main()
