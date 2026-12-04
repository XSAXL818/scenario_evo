"""Positive control for the collision channel.

The recorded corpus has zero collisions in 154 runs / 44,789 frames. That number is only
interpretable if the channel can report a collision at all, so this test drives a synthetic
collision through the monitor and asserts it reaches the safety summary. It does not claim the
physics can produce a collision; it claims the detector is not silently dead.

The real channel is CARLA's own `sensor.other.collision` listener (suite_runtime.py:400/410),
so a fired event is a physical contact, not a derived proxy.
"""
import unittest

from scenario_evo.performance import PerformanceMonitor


class CollisionChannelTests(unittest.TestCase):
    def monitor(self):
        return PerformanceMonitor(0.1)

    def test_a_fired_ego_collision_reaches_the_safety_summary(self):
        monitor = self.monitor()
        monitor.sample(0.0, 0.0, {}, ego_collision=False, any_collision=False)
        monitor.sample(0.1, 0.0, {}, ego_collision=True, any_collision=True)
        monitor.sample(0.2, 0.0, {}, ego_collision=False, any_collision=False)
        safety = monitor.summary()["safety"]
        self.assertTrue(safety["ego_collision"],
                        "a fired collision must survive aggregation, otherwise 0/154 is unreadable")
        self.assertTrue(safety["any_collision"])

    def test_a_clean_run_reports_no_collision(self):
        monitor = self.monitor()
        for step in range(5):
            monitor.sample(step * 0.1, 0.0, {}, ego_collision=False, any_collision=False)
        safety = monitor.summary()["safety"]
        self.assertFalse(safety["ego_collision"])
        self.assertFalse(safety["any_collision"])

    def test_background_contact_is_not_reported_as_ego_contact(self):
        monitor = self.monitor()
        monitor.sample(0.0, 0.0, {}, ego_collision=False, any_collision=True)
        safety = monitor.summary()["safety"]
        self.assertFalse(safety["ego_collision"])
        self.assertTrue(safety["any_collision"])


if __name__ == "__main__":
    unittest.main()
