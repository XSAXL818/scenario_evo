import json
import tempfile
import unittest
from pathlib import Path

from scenario_evo.knowledge_base import (ingest_suite, promote_mechanism, search_kb,
    archive_branch_tree, branch_tree_hash)


class KnowledgeBaseTests(unittest.TestCase):
    def test_branch_tree_identity_survives_timing_changes_but_not_altered_evidence(self):
        tree = {'status': 'complete', 'nodes': [{'valid': True}], 'wall_time_s': 15}
        fingerprint = branch_tree_hash(tree)
        with tempfile.TemporaryDirectory() as tmp:
            kb = Path(tmp)
            dest = archive_branch_tree(kb, tree, fingerprint)
            self.assertEqual(dest, archive_branch_tree(kb, dict(tree, wall_time_s=16), fingerprint))
            dest.write_text(json.dumps(dict(tree, nodes=[])), encoding='utf-8')
            with self.assertRaises(ValueError):
                archive_branch_tree(kb, tree, fingerprint)
            with self.assertRaises(ValueError):
                archive_branch_tree(kb, dict(tree, status='failed'), fingerprint)

    def make_suite(self, root, case_id="case_000001", family="cut_in", map_name="TownA",
                   policy_name="BehaviorAgent", policy_hash="hash-a"):
        cases = root / "cases" / case_id
        cases.mkdir(parents=True)
        scenario = {
            "schema": "carla-test-case-v1", "id": case_id,
            "map": map_name, "policy": {"name": policy_name, "source_sha256": policy_hash},
            "dt": 0.05, "horizon": 12.0,
            "recipe": {"family": family, "parameters": {"distance": 20, "trigger_distance": 10,
                "npc_speed": 12}},
        }
        result = {"valid": True, "failure_labels": ["collision_with_vehicle"],
                  "collision": True, "min_ttc_s": 0.5, "min_clearance_proxy_m": -0.2,
                  "progress_m": 30.0, "collision_time_s": 4.0}
        (cases / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
        (cases / "result.json").write_text(json.dumps(result), encoding="utf-8")
        suite = root / f"{case_id}.suite.json"
        suite.write_text(json.dumps({"cases": [{"id": case_id, "path": f"cases/{case_id}/scenario.json"}]}),
                         encoding="utf-8")
        return suite

    def test_ingest_is_persistent_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "suite"
            suite = self.make_suite(root)
            kb = Path(tmp) / "kb"
            first = ingest_suite(suite, kb)
            second = ingest_suite(suite, kb)
            self.assertEqual(first["observation_count"], 1)
            self.assertEqual(len(first["added"]), 1)
            self.assertEqual(second["added"], [])
            result = search_kb(kb, family="cut_in")
            self.assertEqual(result["mechanisms"][0]["status"], "candidate")
            self.assertEqual(result["observations"][0]["outcome"], "failure_observed")
            self.assertTrue(list((kb / "artifacts").glob("obs_*/scenario.json")))

    def test_cross_context_observations_are_corroborated_and_promotable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            first = self.make_suite(root / "a", case_id="case_a", map_name="TownA",
                                    policy_hash="hash-a")
            second = self.make_suite(root / "b", case_id="case_b", map_name="TownB",
                                     policy_name="OtherPolicy", policy_hash="hash-b")
            ingest_suite(first, kb)
            ingest_suite(second, kb)
            result = search_kb(kb, mechanism="single_npc_cut_in_v1")
            self.assertEqual(result["mechanisms"][0]["status"], "corroborated")
            card = promote_mechanism("single_npc_cut_in_v1", "reusable", kb)
            self.assertEqual(card["status"], "reusable")


if __name__ == "__main__":
    unittest.main()
