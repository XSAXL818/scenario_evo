import copy
import unittest

from scenario_evo.periodic import PeriodicSession, validate_response
from scenario_evo.suite_domain import ALL_FAMILIES, deterministic_recipes, validate_recipe


def platoon_recipe(**overrides):
    parameters = {"head_distance": 52.0, "middle_distance": 36.0, "tail_distance": 22.0,
                  "head_trigger": 66.0, "middle_trigger": 48.0, "tail_trigger": 34.0,
                  "head_speed": 6.0, "middle_speed": 5.0, "tail_speed": 5.5,
                  "head_brake": 0.6, "middle_brake": 0.5, "tail_brake": 0.6,
                  "cascade_delay": 0.4, "ego_brake_threshold": 0.1}
    parameters.update(overrides)
    return {"family": "platoon_release", "parameters": parameters}


class PlatoonRecipeTests(unittest.TestCase):
    def test_family_registered_with_its_own_parameters(self):
        self.assertIn("platoon_release", ALL_FAMILIES)
        self.assertEqual(set(platoon_recipe()["parameters"]), set(ALL_FAMILIES["platoon_release"]))

    def test_valid_recipe_passes(self):
        self.assertIs(validate_recipe(platoon_recipe())["family"], "platoon_release")

    def test_out_of_bounds_and_missing_fields_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "越界"):
            validate_recipe(platoon_recipe(cascade_delay=3.0))
        broken = platoon_recipe()
        broken["parameters"].pop("middle_brake")
        with self.assertRaises(ValueError):
            validate_recipe(broken)

    def test_trigger_bands_cover_each_own_spawn_distance(self):
        bounds = ALL_FAMILIES["platoon_release"]
        for distance, trigger in (("head_distance", "head_trigger"),
                                  ("middle_distance", "middle_trigger"),
                                  ("tail_distance", "tail_trigger")):
            # The ego stops behind the tail car, so a gap threshold below the spawn distance
            # would never fire and the stop gate would be unreachable.
            self.assertGreaterEqual(bounds[trigger][0], bounds[distance][1],
                                    f"{trigger} must cover {distance}")

    def test_generated_recipes_keep_the_lane_order(self):
        for seed in (7, 23, 41):
            for recipe in deterministic_recipes(6, seed, ["platoon_release"]):
                validate_recipe(recipe)
                p = recipe["parameters"]
                # Generated spacing can land exactly on the bound, where float subtraction
                # lands a few ulps below 10, so compare with a tolerance.
                self.assertGreaterEqual(p["middle_distance"] - p["tail_distance"], 10 - 1e-9)
                self.assertGreaterEqual(p["head_distance"] - p["middle_distance"], 10 - 1e-9)


class MultiActorActionTests(unittest.TestCase):
    def test_merge_is_accepted_and_kept_clean(self):
        response = {"reason": "相邻车道车并入", "commands": [
            {"actor": "a", "action": {"type": "merge", "speed_mps": 2.5}},
            {"actor": "b", "action": {"type": "hold"}},
            {"actor": "c", "action": {"type": "follow", "speed_mps": 3.0}}]}
        cleaned = validate_response(response, {"a", "b", "c"})
        self.assertEqual(len(cleaned["commands"]), 3)

    def test_merge_rejects_out_of_range_and_extra_fields(self):
        for bad in ({"type": "merge", "speed_mps": 12},
                    {"type": "merge"},
                    {"type": "merge", "speed_mps": 2.0, "lane": "left"}):
            with self.assertRaises(ValueError):
                validate_response({"reason": "x", "commands": [
                    {"actor": "a", "action": bad}, {"actor": "b", "action": {"type": "hold"}}]},
                    {"a", "b"})

    def test_command_count_must_match_the_actor_set(self):
        two = {"reason": "x", "commands": [{"actor": "a", "action": {"type": "hold"}},
                                           {"actor": "b", "action": {"type": "hold"}}]}
        validate_response(two, {"a", "b"})
        with self.assertRaises(ValueError):
            validate_response(two, {"a", "b", "c"})

    def test_merge_drives_like_follow_for_speed_slew(self):
        state = {"lead": {"speed_mps": 0.0}}
        session = PeriodicSession({"duration_s": 4, "interval_s": 1, "decisions": []}, 0.05,
                                  {"time_s": 0.0, "vehicles": {"lead": {"x": 0, "y": 0,
                                                                        "speed_mps": 0, "yaw_deg": 0}}},
                                  {"lead": {"type": "hold"}}, state)
        session.actions.apply({"commands": [{"actor": "lead",
                                             "action": {"type": "merge", "speed_mps": 5.0}}]}, 0.0)
        # Same smoothing ramp as follow: 2.0 m/s^2 * 0.05 s per step, not a jump to 5.
        self.assertAlmostEqual(session.actions.speed_target("lead", 0.0, 0.05), 0.1)
        self.assertAlmostEqual(session.actions.speed_target("lead", 0.1, 0.05), 0.2)

    def test_switching_back_to_driving_restarts_from_measured_speed(self):
        state = {"lead": {"speed_mps": 0.0}}
        session = PeriodicSession({"duration_s": 4, "interval_s": 1, "decisions": []}, 0.05,
                                  {"time_s": 0.0, "vehicles": {"lead": {"x": 0, "y": 0,
                                                                        "speed_mps": 0, "yaw_deg": 0}}},
                                  {"lead": {"type": "follow", "speed_mps": 3.0}}, state)
        self.assertAlmostEqual(session.actions.speed_target("lead", 0.0, 0.05), 0.1)
        session.actions.apply({"commands": [{"actor": "lead",
                                             "action": {"type": "hold"}}]}, 1.0)
        self.assertEqual(session.actions.speed_target("lead", 0.0, 0.05), 0.0)
        session.actions.apply({"commands": [{"actor": "lead",
                                             "action": {"type": "merge", "speed_mps": 4.0}}]}, 2.0)
        self.assertAlmostEqual(session.actions.speed_target("lead", 0.0, 0.05), 0.1)


if __name__ == "__main__":
    unittest.main()
