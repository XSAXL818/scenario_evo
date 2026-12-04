import unittest

from scenario_evo.suite_runtime import CLEANUP_FAILURES, run_teardown


class Boom(Exception):
    pass


class FakeSensor:
    def __init__(self, fail_on=None):
        self.fail_on, self.calls = fail_on, []

    def stop(self):
        self.calls.append("stop")
        if self.fail_on == "stop":
            raise Boom("stop failed")

    def destroy(self):
        self.calls.append("destroy")
        if self.fail_on == "destroy":
            raise Boom("destroy failed")


class FakeActor:
    def __init__(self, ident):
        self.id = ident


class FakeClient:
    def __init__(self, fail=False):
        self.fail, self.destroyed = fail, []

    def apply_batch_sync(self, commands, synchronous_mode):
        if self.fail:
            raise Boom("server wedged")
        self.destroyed = list(commands)
        return []


class FakeLight:
    def __init__(self, fail=False):
        self.fail, self.state, self.frozen = fail, None, None

    def set_state(self, state):
        if self.fail:
            raise Boom("light state")
        self.state = state

    def freeze(self, frozen):
        self.frozen = frozen


class FakeWorld:
    def __init__(self, fail_weather=False, fail_settings=False):
        self.fail_weather = fail_weather
        self.fail_settings = fail_settings
        self.weather = None
        self.settings = None

    def set_weather(self, weather):
        if self.fail_weather:
            raise Boom("weather")
        self.weather = weather

    def apply_settings(self, settings):
        if self.fail_settings:
            raise Boom("settings")
        self.settings = settings


class TeardownTests(unittest.TestCase):
    def test_clean_teardown_reports_ok(self):
        report = run_teardown(FakeClient(), FakeWorld(), [FakeSensor()], [FakeActor(1)],
                              {"cloudiness": 0}, [], "previous", True)
        self.assertTrue(report["ok"])
        self.assertEqual(report["failures"], [])

    def test_wedged_server_does_not_raise_and_is_recorded(self):
        report = run_teardown(FakeClient(fail=True), FakeWorld(), [], [FakeActor(1)],
                              None, [], None, False)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failures"][0]["step"], "destroy_actors")

    def test_every_later_step_still_runs_after_a_failure(self):
        # The old code chained these, so one failure skipped all the rest.
        world = FakeWorld()
        light = FakeLight()
        report = run_teardown(FakeClient(fail=True), world, [], [FakeActor(1)],
                              {"cloudiness": 0}, [(light, "Green", False)], None, False)
        self.assertFalse(report["ok"])
        self.assertEqual(world.weather, {"cloudiness": 0})
        self.assertEqual(light.state, "Green")
        self.assertIs(light.frozen, False)

    def test_sensor_failure_is_recorded_per_step(self):
        report = run_teardown(FakeClient(), FakeWorld(), [FakeSensor(fail_on="destroy")],
                              [], None, [], None, False)
        self.assertFalse(report["ok"])
        self.assertEqual([item["step"] for item in report["failures"]], ["sensor[0].destroy"])

    def test_settings_are_restored_only_when_they_were_changed(self):
        world = FakeWorld()
        report = run_teardown(FakeClient(), world, [], [], None, [], "previous", True)
        self.assertTrue(report["ok"])
        self.assertEqual(world.settings, "previous")
        report = run_teardown(FakeClient(), FakeWorld(), [], [], None, [], "previous", False)
        self.assertTrue(report["ok"])


if __name__ == "__main__":
    unittest.main()
