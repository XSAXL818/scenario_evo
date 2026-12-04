import unittest

from scenario_evo.periodic import EVENTS_COMPLETE_FAMILIES, PERIODIC_FAMILIES
from scenario_evo.suite_domain import ALL_FAMILIES, deterministic_recipes, validate_recipe


def queue_occupy_recipe(**overrides):
    parameters = {"head_distance": 36.0, "tail_distance": 20.0, "side_distance": 46.0,
                  "head_trigger": 48.0, "tail_trigger": 34.0, "side_trigger": 62.0,
                  "head_speed": 6.0, "tail_speed": 5.0, "side_speed": 6.0,
                  "head_brake": 0.6, "tail_brake": 0.5, "side_brake": 0.8,
                  "queue_delay": 0.4, "ego_brake_threshold": 0.1}
    parameters.update(overrides)
    return {"family": "queue_occupy", "parameters": parameters}


class QueueOccupyRecipeTests(unittest.TestCase):
    def test_family_registered_and_accepted_by_the_periodic_interface(self):
        self.assertIn("queue_occupy", ALL_FAMILIES)
        self.assertIn("queue_occupy", PERIODIC_FAMILIES)

    def test_side_actor_family_requires_events_complete_takeover(self):
        # A car left in the adjacent lane must be ahead of the ego when online control starts.
        self.assertIn("queue_occupy", EVENTS_COMPLETE_FAMILIES)
        self.assertIn("cutin_online", EVENTS_COMPLETE_FAMILIES)

    def test_valid_recipe_passes(self):
        self.assertEqual(validate_recipe(queue_occupy_recipe())["family"], "queue_occupy")

    def test_spacing_violations_are_rejected(self):
        # Each pair stays inside its own bounds, so the spacing rule is what rejects it.
        with self.assertRaisesRegex(ValueError, "队列两车"):
            validate_recipe(queue_occupy_recipe(tail_distance=22.0, head_distance=30.0))
        with self.assertRaisesRegex(ValueError, "侧车须在队列头车前方"):
            validate_recipe(queue_occupy_recipe(head_distance=39.0, side_distance=45.0))
        with self.assertRaisesRegex(ValueError, "越界"):
            validate_recipe(queue_occupy_recipe(tail_distance=8.0))

    def test_trigger_bands_cover_each_own_spawn_distance(self):
        bounds = ALL_FAMILIES["queue_occupy"]
        for distance, trigger in (("head_distance", "head_trigger"),
                                  ("tail_distance", "tail_trigger"),
                                  ("side_distance", "side_trigger")):
            # An unreachable band would leave that actor's prefix event pending forever, and
            # events_complete takeover would never happen.
            self.assertGreaterEqual(bounds[trigger][1], bounds[distance][1],
                                    f"{trigger} must reach {distance}")

    def test_generated_recipes_respect_the_spacing_clamps(self):
        for seed in (23, 47, 91):
            for recipe in deterministic_recipes(6, seed, ["queue_occupy"]):
                validate_recipe(recipe)
                p = recipe["parameters"]
                self.assertGreaterEqual(p["head_distance"] - p["tail_distance"], 10 - 1e-9)
                self.assertGreaterEqual(p["side_distance"] - p["head_distance"], 8 - 1e-9)


if __name__ == "__main__":
    unittest.main()
