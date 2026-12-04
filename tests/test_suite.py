import copy
import json
from pathlib import Path
import tempfile
import unittest
from scenario_evo.bootstrap import activate
activate()
from scenario_evo.suite_domain import canonical_hash, deterministic_recipes, validate_recipe, validate_case
from scenario_evo.suite_export import export_case


class SuiteTests(unittest.TestCase):
    def case(self, family="stopped_vehicle"):
        pose = {"x": 1.0, "y": 2.0, "z": 0.5, "yaw": 90.0}
        recipe = next(x for x in deterministic_recipes(3, 42) if x["family"] == family)
        return {"schema": "carla-test-case-v1", "id": "case_test", "seed": 42,
            "recipe": recipe, "policy": {"name": "BehaviorAgent", "behavior": "normal"},
            "dt": 0.05, "horizon": 12, "map": "Carla/Maps/Town10HD_Opt",
            "route": [pose.copy() for _ in range(150)], "ego_spawn": pose,
            "npc_spawn": {**pose, "x": 45.0}}

    def test_recipe_rejects_policy_manipulation(self):
        value = {"family": "lead_brake", "parameters": {"distance": 20, "trigger_distance": 15,
            "npc_speed": 8, "brake": 0.7, "ego_reaction": 2}}
        with self.assertRaises(ValueError):
            validate_recipe(value)

    def test_recipe_rejects_nan_boolean_and_unknown_family(self):
        for value in [float("nan"), True, -1, 1000]:
            with self.assertRaises(ValueError):
                validate_recipe({"family": "stopped_vehicle", "parameters": {"distance": value}})
        with self.assertRaises(ValueError):
            validate_recipe({"family": "unknown", "parameters": {}})

    def test_ego_policy_is_a_whitelisted_factor(self):
        # The ego behaviour used to be pinned to "normal", which made "does the effect depend on
        # the ego policy?" untestable by construction. It is now an explicit factor with a
        # whitelist; the case fingerprint still has to be recomputed when it changes.
        from scenario_evo.interaction import interaction_hash

        for behavior in ("cautious", "aggressive"):
            case = self.case()
            case["policy"]["behavior"] = behavior
            case.pop("content_hash", None)
            case["content_hash"] = interaction_hash(case)
            validate_case(case)  # must not raise

        unknown = self.case()
        unknown["policy"]["behavior"] = "reckless"
        unknown.pop("content_hash", None)
        unknown["content_hash"] = interaction_hash(unknown)
        with self.assertRaises(ValueError):
            validate_case(unknown)

    def test_sampling_reproducible_and_three_families(self):
        self.assertEqual(deterministic_recipes(9, 42), deterministic_recipes(9, 42))
        self.assertEqual(len(set(x["family"] for x in deterministic_recipes(3, 1))), 3)

    def test_hash_independent_of_dictionary_order(self):
        self.assertEqual(canonical_hash({"a": 1, "b": 2}), canonical_hash({"b": 2, "a": 1}))

    def test_json_python_export_without_xosc_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "case"
            status = export_case(self.case(), folder)
            self.assertEqual(status["json"], "exported")
            compile((folder / "run.py").read_text(encoding="utf-8"), "run.py", "exec")
            self.assertFalse((folder / "scenario.xosc").exists())
            self.assertEqual(json.loads((folder / "scenario.json").read_text())["id"], "case_test")

    def test_dynamic_xosc_not_falsely_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "case"
            status = export_case(self.case("cut_in"), folder)
            self.assertEqual(status["python"], "exported_requires_project_runtime")
            self.assertFalse((folder / "scenario.xosc").exists())

    def test_scenario_space_has_exactly_one_non_vehicle_family(self):
        # This used to assert that the space held only motor vehicles. The framework's purpose is
        # to find ego defects in hazards of any kind, and a pedestrian crossing is such a hazard,
        # so exactly one non-vehicle family is admitted. Keep this assertion narrow: adding more
        # should be a deliberate decision, not an accident.
        from scenario_evo.suite_domain import FAMILIES

        non_vehicle = {"pedestrian_cross"}
        self.assertTrue(non_vehicle <= set(FAMILIES))
        self.assertEqual(set(FAMILIES) - non_vehicle,
                         {"lead_brake", "stopped_vehicle", "cut_in"})

    def test_project_local_carla_module_is_loaded(self):
        import carla
        self.assertIn("scenario_evo_demo", carla.__file__.replace("\\", "/"))
        self.assertIn("vendor/carla_1_0", carla.__file__.replace("\\", "/"))


if __name__ == "__main__":
    unittest.main()
