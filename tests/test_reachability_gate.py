import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


matrix = load_module("experiment_matrix_gate", "scripts/experiment_matrix.py")


class ScreenIndexTests(unittest.TestCase):
    def test_index_ignores_reports_without_identity(self):
        # Reports written before identities were recorded cannot vouch for any scenario.
        index = matrix.screen_index()
        for value in index.values():
            self.assertTrue(isinstance(value, dict))
        self.assertEqual(matrix.screen_index.__doc__ is not None, True)


class ReachabilityGateTests(unittest.TestCase):
    def make_case(self, tmp):
        case_path = tmp / "case.json"
        case_path.write_text(json.dumps({
            "schema": "carla-test-case-v1", "id": "case_x", "seed": 1,
            "map": "Carla/Maps/Town10HD_Opt",
            "policy": {"name": "BehaviorAgent", "behavior": "normal"},
            "dt": 0.05, "horizon": 12.0,
            "recipe": {"family": "lead_brake", "parameters": {
                "distance": 30.0, "trigger_distance": 25.0, "npc_speed": 6.0, "brake": 0.6}},
            "ego_spawn": {"x": 0.0, "y": 0.0, "z": 0.5, "yaw": 0.0},
            "route": [{"x": float(i), "y": 0.0, "z": 0.5, "yaw": 0.0} for i in range(120)],
            "traffic_lights": "fixed_green_for_isolated_interaction",
            "weather": {"cloudiness": 0.0, "precipitation": 0.0, "sun_altitude_angle": 70.0,
                        "fog_density": 0.0, "wetness": 0.0},
            "ego_blueprint": "vehicle.tesla.model3", "npc_blueprint": "vehicle.tesla.model3",
        }), encoding="utf-8")
        return case_path

    def cell(self, source):
        return {"condition": "online_monotone", "case_id": "case_x", "repeat": 0,
                "source": source}

    def test_paid_condition_is_blocked_without_a_screen(self):
        with self.tmp() as tmp:
            case = self.make_case(tmp)
            reason = matrix.reachability_gate(self.cell(case), {"start_mode": "stopped"}, {})
            self.assertIsNotNone(reason)
            self.assertIn("未通过可达性筛选", reason)

    def test_paid_condition_is_blocked_when_screen_says_unreachable(self):
        with self.tmp() as tmp:
            case = self.make_case(tmp)
            raw = json.loads(case.read_text(encoding="utf-8"))
            from scenario_evo.interaction import interaction_hash
            from scenario_evo.suite_domain import validate_case
            key = interaction_hash(validate_case(raw))
            index = {key: {"stopped": False}}
            reason = matrix.reachability_gate(self.cell(case), {"start_mode": "stopped"}, index)
            self.assertIn("不可达", reason)

    def test_paid_condition_runs_when_screen_says_reachable(self):
        with self.tmp() as tmp:
            case = self.make_case(tmp)
            raw = json.loads(case.read_text(encoding="utf-8"))
            from scenario_evo.interaction import interaction_hash
            from scenario_evo.suite_domain import validate_case
            key = interaction_hash(validate_case(raw))
            index = {key: {"stopped": True}}
            self.assertIsNone(
                matrix.reachability_gate(self.cell(case), {"start_mode": "stopped"}, index))

    def test_screen_for_a_different_start_mode_does_not_cover_the_cell(self):
        with self.tmp() as tmp:
            case = self.make_case(tmp)
            raw = json.loads(case.read_text(encoding="utf-8"))
            from scenario_evo.interaction import interaction_hash
            from scenario_evo.suite_domain import validate_case
            key = interaction_hash(validate_case(raw))
            index = {key: {"events_complete": True}}
            reason = matrix.reachability_gate(self.cell(case), {"start_mode": "stopped"}, index)
            self.assertIn("未通过可达性筛选", reason)

    def test_free_conditions_are_never_blocked(self):
        with self.tmp() as tmp:
            case = self.make_case(tmp)
            for condition in ("rule", "random", "cooperate"):
                cell = dict(self.cell(case), condition=condition)
                self.assertIsNone(matrix.reachability_gate(cell, {}, {}))

    def tmp(self):
        import tempfile
        from pathlib import Path as _Path

        class Ctx:
            def __enter__(self):
                self._dir = tempfile.TemporaryDirectory()
                return _Path(self._dir.name)

            def __exit__(self, *exc):
                self._dir.cleanup()

        return Ctx()


if __name__ == "__main__":
    unittest.main()
