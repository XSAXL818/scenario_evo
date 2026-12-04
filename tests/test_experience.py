import unittest

from scenario_evo.experience import build_index, classify_outcome, make_card, retrieve


class ExperienceTests(unittest.TestCase):
    def recipe(self, family="lead_brake", distance=20):
        if family == "lead_brake":
            return {"family": family, "parameters": {"distance": distance,
                "trigger_distance": 15, "npc_speed": 8, "brake": 0.8}}
        if family == "cut_in":
            return {"family": family, "parameters": {"distance": distance,
                "trigger_distance": 12, "npc_speed": 10}}
        return {"family": family, "parameters": {"distance": distance}}

    def test_outcome_classification(self):
        self.assertEqual(classify_outcome({"valid": False}), "invalid")
        self.assertEqual(classify_outcome({"valid": True, "failure_labels": ["collision_with_vehicle"]}),
                         "failure_observed")
        self.assertEqual(classify_outcome({"valid": True, "failure_labels": [], "min_ttc_s": 1.2}),
                         "near_miss")
        self.assertEqual(classify_outcome({"valid": True, "failure_labels": [], "min_ttc_s": 4.0,
                                           "min_clearance_proxy_m": 8.0}), "safe_observation")

    def test_retrieval_prefers_same_family_and_near_failure(self):
        cards = [
            make_card("case_1", self.recipe(distance=20), {"valid": True, "failure_labels": [],
                "min_ttc_s": 1.2}),
            make_card("case_2", self.recipe(distance=38), {"valid": True, "failure_labels": [],
                "min_ttc_s": 4.0, "min_clearance_proxy_m": 8.0}),
            make_card("case_3", self.recipe("cut_in", distance=20), {"valid": True,
                "failure_labels": ["collision_with_vehicle"]}),
        ]
        selected = retrieve(cards, [self.recipe(distance=21)], 2)
        self.assertEqual([c["case_id"] for c in selected], ["case_1", "case_2"])

    def test_index_has_auditable_counts(self):
        card = make_card("case_1", self.recipe(), {"valid": False})
        index = build_index([card])
        self.assertEqual(index["schema"], "carla-experience-index-v1")
        self.assertEqual(index["counts"]["invalid"], 1)


if __name__ == "__main__":
    unittest.main()
