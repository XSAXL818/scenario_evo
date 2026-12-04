import unittest

from scenario_evo.suite_domain import ALL_FAMILIES, deterministic_recipes, validate_recipe


def queue_recipe(**overrides):
    parameters = {"lead_distance": 48.0, "queue_distance": 26.0,
                  "lead_trigger_distance": 50.0, "queue_trigger_distance": 18.0,
                  "lead_speed": 6.0, "queue_speed": 4.5,
                  "lead_brake": 0.6, "queue_brake": 0.5,
                  "queue_delay": 0.5, "ego_brake_threshold": 0.15}
    parameters.update(overrides)
    return {"family": "queue_chain", "parameters": parameters}


class QueueChainRecipeTests(unittest.TestCase):
    def test_family_is_registered_with_its_own_parameters(self):
        self.assertIn("queue_chain", ALL_FAMILIES)
        self.assertEqual(set(queue_recipe()["parameters"]), set(ALL_FAMILIES["queue_chain"]))

    def test_valid_recipe_passes(self):
        self.assertIs(validate_recipe(queue_recipe())["family"], "queue_chain")

    def test_parameter_bounds_already_imply_the_spacing_invariant(self):
        # validate_recipe keeps the spacing checks as defence in depth, but with the declared
        # bounds they can never fire: queue_distance >= 18 and lead_distance <= 52 ... so the
        # worst legal case is lead=42, queue=30, which still leaves 12 m.
        bounds = ALL_FAMILIES["queue_chain"]
        lead_low, lead_high = bounds["lead_distance"]
        queue_low, queue_high = bounds["queue_distance"]
        self.assertGreaterEqual(queue_low, 12)
        self.assertGreaterEqual(lead_low - queue_high, 12)
        # A legal recipe therefore always satisfies the invariant.
        recipe = queue_recipe(lead_distance=lead_low, queue_distance=queue_high)
        validate_recipe(recipe)
        self.assertGreaterEqual(recipe["parameters"]["lead_distance"]
                                - recipe["parameters"]["queue_distance"], 12)

    def test_out_of_bounds_parameters_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "越界"):
            validate_recipe(queue_recipe(lead_brake=1.4))
        with self.assertRaisesRegex(ValueError, "越界"):
            validate_recipe(queue_recipe(queue_speed=0.5))

    def test_missing_or_extra_fields_are_rejected(self):
        broken = queue_recipe()
        broken["parameters"].pop("queue_delay")
        with self.assertRaises(ValueError):
            validate_recipe(broken)
        extra = queue_recipe()
        extra["parameters"]["merge_delay"] = 0.5
        with self.assertRaises(ValueError):
            validate_recipe(extra)

    def test_generated_recipes_always_respect_the_spacing_rules(self):
        for seed in (7, 11, 23):
            recipes = deterministic_recipes(6, seed, ["queue_chain"])
            for recipe in recipes:
                validate_recipe(recipe)
                parameters = recipe["parameters"]
                self.assertGreaterEqual(parameters["queue_distance"], 12)
                self.assertGreaterEqual(parameters["lead_distance"] - parameters["queue_distance"], 12)

    def test_head_car_trigger_is_wide_enough_to_fire(self):
        # The head car's own gap starts at lead_distance, so its trigger band must cover it;
        # otherwise the brake event never starts and the stop gate is unreachable.
        low, high = ALL_FAMILIES["queue_chain"]["lead_trigger_distance"]
        lead_low, lead_high = ALL_FAMILIES["queue_chain"]["lead_distance"]
        self.assertGreaterEqual(low, lead_low)


if __name__ == "__main__":
    unittest.main()
