"""自车策略作为显式实验因子：白名单、变体构造、provenance。

第 23 轮发现校验器硬性拒绝非 normal 的行为，使"效应是否依赖自车策略"这个问题
在架构上不可检验。这组测试锁定解除后的三条不变量。
"""
import importlib.util
import json
import unittest
from pathlib import Path

from scenario_evo.interaction import interaction_hash
from scenario_evo.suite_domain import EGO_BEHAVIORS, EGO_PERCEPTIONS, validate_case
from scenario_evo.suite_runtime import filter_occluded_vehicles, policy_spec

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "outputs/experiment_cases/cases/case_000003/scenario.json"


def load_variant_builder():
    spec = importlib.util.spec_from_file_location(
        "make_policy_variant", ROOT / "scripts" / "make_policy_variant.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PolicyWhitelistTests(unittest.TestCase):
    def test_carla_presets_are_accepted(self):
        self.assertEqual(set(EGO_BEHAVIORS), {"normal", "cautious", "aggressive"})

    def test_unknown_behaviour_is_rejected(self):
        case = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        case["policy"]["behavior"] = "reckless"
        case.pop("content_hash", None)
        case["content_hash"] = interaction_hash(case)
        with self.assertRaises(ValueError):
            validate_case(case)

    def test_non_behavior_agent_policy_is_still_rejected(self):
        case = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        case["policy"]["name"] = "SomeOtherAgent"
        case.pop("content_hash", None)
        case["content_hash"] = interaction_hash(case)
        with self.assertRaises(ValueError):
            validate_case(case)


class PolicyProvenanceTests(unittest.TestCase):
    def test_spec_follows_its_argument(self):
        # Hardcoding this was the defect: a cautious run would have been recorded as normal.
        self.assertEqual(policy_spec("cautious")["behavior"], "cautious")
        self.assertEqual(policy_spec("aggressive")["configuration"], "official_defaults_aggressive")
        self.assertEqual(policy_spec()["behavior"], "normal")

    def test_source_hash_does_not_depend_on_behaviour(self):
        # The code hash identifies the policy implementation, not the preset.
        hashes = {policy_spec(b)["source_sha256"] for b in EGO_BEHAVIORS}
        self.assertEqual(len(hashes), 1)


class PolicyVariantTests(unittest.TestCase):
    def setUp(self):
        self.builder = load_variant_builder()
        self.case = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_variant_gets_a_fresh_fingerprint_and_validates(self):
        variant = self.builder.build_variant(self.case, "aggressive")
        self.assertEqual(variant["policy"]["behavior"], "aggressive")
        self.assertNotEqual(variant["content_hash"], self.case.get("content_hash"))
        self.assertEqual(variant["content_hash"], interaction_hash(variant))
        validate_case(variant)  # must not raise

    def test_variant_id_distinguishes_it_from_the_origin(self):
        variant = self.builder.build_variant(self.case, "cautious")
        self.assertTrue(variant["id"].endswith("__cautious"))
        self.assertNotEqual(variant["id"], self.case.get("id"))

    def test_tampering_without_recomputing_the_hash_is_detected(self):
        tampered = json.loads(json.dumps(self.case))
        tampered["policy"]["behavior"] = "cautious"  # fingerprint not recomputed
        with self.assertRaises(ValueError):
            validate_case(tampered)

    def test_unknown_behaviour_is_refused_by_the_builder(self):
        with self.assertRaises(ValueError):
            self.builder.build_variant(self.case, "reckless")


class LineOfSightOcclusionTests(unittest.TestCase):
    """验证几何视线遮挡感知过滤器（los_occluded）与策略指纹区分度。"""

    def test_perception_modes_have_distinct_source_hashes_and_observation_specs(self):
        self.assertEqual(set(EGO_PERCEPTIONS), {"ground_truth", "los_occluded"})
        gt = policy_spec("normal", "ground_truth")
        los = policy_spec("normal", "los_occluded")
        self.assertNotEqual(gt["source_sha256"], los["source_sha256"])
        self.assertEqual(los["perception"], "los_occluded")
        self.assertIn("Line-of-Sight", los["observation"])

    def test_occluder_blocks_stationary_obstacle_until_it_swerves_out(self):
        from types import SimpleNamespace

        def dummy_car(cid, x, y):
            return SimpleNamespace(
                id=cid,
                get_location=lambda: SimpleNamespace(x=x, y=y),
                bounding_box=SimpleNamespace(extent=SimpleNamespace(x=2.35, y=0.95)),
            )

        ego_loc = SimpleNamespace(x=0.0, y=0.0)
        ego_fwd = (1.0, 0.0)
        occluder_in_lane = dummy_car(1, 14.0, 0.0)
        obstacle_ahead = dummy_car(2, 35.0, 0.0)

        # Before evasion: occluder at (14, 0) blocks sight ray to obstacle at (35, 0)
        visible_before = filter_occluded_vehicles(ego_loc, ego_fwd, [occluder_in_lane, obstacle_ahead])
        self.assertEqual([v.id for v in visible_before], [1])

        # After evasion: occluder at (18, 3.5) is in the adjacent lane; obstacle is now visible
        occluder_evaded = dummy_car(1, 18.0, 3.5)
        visible_after = filter_occluded_vehicles(ego_loc, ego_fwd, [occluder_evaded, obstacle_ahead])
        self.assertEqual(sorted(v.id for v in visible_after), [1, 2])



if __name__ == "__main__":
    unittest.main()
