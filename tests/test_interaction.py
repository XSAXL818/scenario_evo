import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scenario_evo.bootstrap import activate
activate()
from scenario_evo.interaction import (EventScheduler, interaction_hash, straight_target_pose,
    background_speed_limit, NPC_SAFETY, event_diagnostics, recipe_preflight)
from scenario_evo.suite_domain import deterministic_recipes, validate_case
from scenario_evo.suite_runtime import SuiteRuntime, policy_spec
from scenario_evo.suite_export import export_case
from scenario_evo.knowledge_base import ingest_suite, search_kb, promote_mechanism


class StraightMap:
    name = "test/StraightRoad"

    def get_waypoint(self, location):
        import carla

        class Waypoint:
            lane_type = SimpleNamespace(name="Driving")
            lane_id = 1

            def __init__(self, y):
                self.transform = carla.Transform(carla.Location(x=location.x, y=y, z=0))

            def get_right_lane(self):
                return Waypoint(3.5)

            def get_left_lane(self):
                return None

        return Waypoint(0)


def compiled_case():
    runtime = SuiteRuntime.__new__(SuiteRuntime)
    runtime.map = StraightMap()
    runtime.policy = policy_spec()
    route = [{"x": float(i), "y": 0, "z": 0, "yaw": 0} for i in range(171)]
    recipe = deterministic_recipes(1, 42, ["brake_then_merge"])[0]
    return runtime.compile(recipe, route, "case_multi", 42)


class InteractionTests(unittest.TestCase):
    def test_background_guard_reserves_room_for_merge_without_touching_ego(self):
        states = {"lead": {"longitudinal_m": 20, "route_lateral_m": 0, "speed_mps": 0},
                  "merging": {"longitudinal_m": 10, "route_lateral_m": 3.5, "speed_mps": 9, "merging": True}}
        extents = {aid: (2.35, 1.05) for aid in states}
        limit, reason = background_speed_limit("merging", states, extents, 9, NPC_SAFETY)
        self.assertLess(limit, 3)
        self.assertEqual(reason["actor"], "lead")
        self.assertEqual(background_speed_limit("lead", states, extents, 5, NPC_SAFETY), (5, None))
        states["lead"]["longitudinal_m"] = 14
        self.assertEqual(background_speed_limit("merging", states, extents, 9, NPC_SAFETY)[0], 0)
        self.assertEqual(background_speed_limit("merging", states, extents, 9, {**NPC_SAFETY, "mode": "off"}), (9, None))

    def test_event_diagnostics_late_dependency_and_non_simultaneous_gates(self):
        events = compiled_case()["events"]
        rows = [{"time_s": 15.5, "progress_m": 20, "ego_previous_brake": 0,
                 "actors": {"lead": {"longitudinal_m": 15}, "merging": {"longitudinal_m": 15}}}]
        diagnostics = event_diagnostics(events, {"lead_brakes": 15.5}, {}, rows, 16)
        self.assertIn("delay_satisfied", diagnostics[1]["unmet_conditions"])
        self.assertEqual(diagnostics[0]["remaining_budget_at_start_s"], 0.5)
        rows = [{"time_s": 2, "progress_m": 20, "ego_previous_brake": 1,
                 "actors": {"lead": {"longitudinal_m": 10}, "merging": {"longitudinal_m": 100}}},
                {"time_s": 3, "progress_m": 20, "ego_previous_brake": 0,
                 "actors": {"lead": {"longitudinal_m": 10}, "merging": {"longitudinal_m": 10}}}]
        diagnostics = event_diagnostics(events, {"lead_brakes": 0}, {}, rows, 16)
        self.assertEqual(diagnostics[1]["unmet_conditions"], ["conditions_not_simultaneous"])

    def test_preflight_is_advisory_and_flags_time_budget(self):
        recipe = compiled_case()["recipe"]
        recipe["parameters"].update(lead_distance=50, trigger_distance=18, lead_speed=7.2)
        value = recipe_preflight(recipe)
        self.assertEqual(value["scope"], "advisory_not_validation")
        self.assertIn("little_time_for_merge_under_assumed_speed", value["warnings"])

    def test_legacy_multi_evidence_is_not_retrieved_as_collision_free(self):
        case = compiled_case()
        with tempfile.TemporaryDirectory() as tmp:
            root, kb = Path(tmp) / "suite", Path(tmp) / "kb"
            folder = root / "cases" / case["id"]
            export_case(case, folder)
            result = {"case_id": case["id"], "content_hash": case["content_hash"],
                      "runtime_semantics": "multi-vehicle-events-v2.1-route-offset",
                      "valid": True, "failure_labels": [], "collision": False}
            (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
            suite = root / "suite.json"
            suite.write_text(json.dumps({"cases": [{"id": case["id"], "path": "cases/" + case["id"] + "/scenario.json"}]}))
            ingest_suite(suite, kb)
            found = search_kb(kb, family="brake_then_merge")
            self.assertEqual(found["observations"], [])
            self.assertEqual(found["mechanisms"][0]["evidence"]["observation_count"], 0)
            self.assertTrue(list((kb / "artifacts").glob("*/result.json")))

    def test_compiled_path_target_keeps_lane_before_merge(self):
        route = [{"x": 10, "y": float(i), "z": 0, "yaw": 90} for i in range(100)]
        location = SimpleNamespace(x=6.5, y=40)
        before = straight_target_pose(route, location, 3.5)
        during = straight_target_pose(route, location, 0)
        self.assertAlmostEqual(before["x"], 6.5)
        self.assertAlmostEqual(during["x"], 10)
        self.assertEqual(before["y"], 46)
        self.assertEqual(during["y"], 46)
        self.assertEqual(route[46]["x"], 10)

    def test_compile_two_roles_and_exact_spawns(self):
        case = compiled_case()
        self.assertEqual(case["schema"], "carla-test-case-v2")
        self.assertEqual([a["id"] for a in case["actors"]], ["lead", "merging"])
        self.assertNotIn("npc_spawn", case)
        self.assertEqual(case["actors"][1]["spawn"]["y"], 3.5)
        self.assertEqual(case["events"][1]["trigger"]["after"], "lead_brakes")

    def test_events_require_dependency_delay_and_ego_response(self):
        scheduler = EventScheduler(compiled_case()["events"])
        states = {aid: {"longitudinal_m": 10} for aid in ("lead", "merging")}
        self.assertEqual(scheduler.advance(0, 0, 1, states), [])
        self.assertEqual([e["id"] for e in scheduler.advance(1, 6, 1, states)], ["lead_brakes"])
        self.assertEqual(scheduler.advance(1, 6, 1, states), [])
        self.assertEqual(scheduler.advance(3, 6, 0, states), [])
        states["merging"]["longitudinal_m"] = -1
        self.assertEqual(scheduler.advance(3, 6, 1, states), [])
        states["merging"]["longitudinal_m"] = 10
        self.assertEqual([e["id"] for e in scheduler.advance(3, 6, 1, states)], ["merge_on_response"])
        self.assertEqual(scheduler.advance(4, 6, 1, states), [])

    def test_no_timeout_fallback(self):
        scheduler = EventScheduler(compiled_case()["events"])
        states = {aid: {"longitudinal_m": 100} for aid in ("lead", "merging")}
        self.assertEqual(scheduler.advance(16, 20, 1, states), [])

    def test_reject_cycles_ego_control_and_initial_overlap(self):
        original = compiled_case()
        mutations = [lambda c: c["events"][0]["trigger"].update(after="merge_on_response"),
                     lambda c: c["events"][0].update(actor="ego"),
                     lambda c: c["actors"][1].update(spawn=c["ego_spawn"]),
                     lambda c: c["events"][0]["trigger"].update(delay_s=True)]
        for mutate in mutations:
            case = copy.deepcopy(original)
            mutate(case)
            case["content_hash"] = interaction_hash(case)
            with self.assertRaises(ValueError):
                validate_case(case)

    def test_hash_protects_event_and_actor_changes(self):
        case = compiled_case()
        case["events"][1]["trigger"]["delay_s"] += 0.1
        with self.assertRaises(ValueError):
            validate_case(case)

    def test_representation_allows_third_role(self):
        case = compiled_case()
        actor = copy.deepcopy(case["actors"][0])
        actor.update(id="following", role="following_vehicle", spawn={"x": -20, "y": 0, "z": 0.5, "yaw": 0})
        case["actors"].append(actor)
        case["content_hash"] = interaction_hash(case)
        validate_case(case)

    def test_multi_export_and_evidence_ingestion(self):
        case = compiled_case()
        with tempfile.TemporaryDirectory() as tmp:
            root, kb = Path(tmp) / "suite", Path(tmp) / "kb"
            folder = root / "custom_cases" / case["id"]
            exports = export_case(case, folder)
            self.assertEqual(exports["json"], "exported")
            self.assertFalse((folder / "scenario.xosc").exists())
            result = {"case_id": case["id"], "content_hash": case["content_hash"], "valid": False,
                "runtime_semantics": "multi-vehicle-events-v2.2-npc-safety",
                "failure_labels": [], "event_status": [{"id": "merge_on_response", "status": "not_triggered"}]}
            (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
            suite = root / "suite.json"
            suite.write_text(json.dumps({"cases": [{"id": case["id"],
                "hash": case["content_hash"], "path": f"custom_cases/{case['id']}/scenario.json"}]}), encoding="utf-8")
            ingest_suite(suite, kb)
            found = search_kb(kb, family="brake_then_merge")
            self.assertEqual(found["mechanisms"][0]["status"], "candidate")
            self.assertEqual(found["observations"][0]["interaction"]["event_status"], result["event_status"])
            self.assertTrue(list((kb / "artifacts").glob("*/scenario.json")))
            mid = found["mechanisms"][0]["mechanism_id"]
            promote_mechanism(mid, "retired", kb)
            ingest_suite(suite, kb)
            self.assertEqual(search_kb(kb)["mechanisms"], [])
            self.assertEqual(search_kb(kb, status="retired")["mechanisms"][0]["status"], "retired")

    def test_campaign_uses_selected_family_and_mocked_llm_contract(self):
        from scenario_evo.campaign import main
        case = compiled_case()
        def compile_case(recipe, route, case_id, seed):
            value = copy.deepcopy(case)
            value.update(id=case_id, seed=seed, recipe=recipe)
            value["content_hash"] = interaction_hash(value)
            return value
        runtime = SimpleNamespace(map=StraightMap(), policy=case["policy"],
            discover=lambda: [case["route"]], compile=compile_case)
        calls = []

        class Client:
            model, records = "test", []

            def ask(self, role, payload):
                calls.append((role, payload))
                if role == "campaign_constructor":
                    return {"recipes": payload["examples"]}
                return {}

        def run(value):
            return {"case_id": value["id"], "content_hash": value["content_hash"], "valid": False,
                    "failure_labels": [], "simulated_time_s": 0, "policy": value["policy"],
                    "event_status": [{"id": "merge_on_response", "status": "not_triggered"}]}
        runtime.run = run
        with tempfile.TemporaryDirectory() as tmp, patch("scenario_evo.campaign.SuiteRuntime", return_value=runtime), patch("scenario_evo.llm.ChatClient", Client):
            out = Path(tmp) / "out"
            code = main(["generate", "--mode", "llm", "--families", "brake_then_merge",
                         "--count", "2", "--batch-size", "1", "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual([role for role, _ in calls], ["campaign_planner", "campaign_constructor", "campaign_analyst", "campaign_scheduler"] * 2)
            self.assertEqual(list(calls[0][1]["supported_families"]), ["brake_then_merge"])
            self.assertEqual(calls[2][1]["results"][0]["recipe"], calls[1][1]["examples"][0])
            self.assertEqual(len(calls[4][1]["memory"]), 1)
            self.assertEqual(calls[4][1]["retrieved_experience"][0]["outcome"], "invalid")
            # Persisted request is a snapshot from before the second batch.
            saved = json.loads((out / "agent_messages.json").read_text(encoding="utf-8"))
            # Inputs must not grow retroactively as campaign memory grows.
            self.assertEqual(len(saved[4]["input"]["memory"]), 1)
            self.assertEqual(len(saved[0]["input"]["memory"]), 0)
            self.assertEqual(len(saved[2]["input"]["previous_memory"]), 0)
            self.assertEqual(saved[6]["input"]["results"][0]["case_id"], "case_000002")
            self.assertEqual(len(json.loads((out / "suite.json").read_text())["cases"]), 2)
            self.assertEqual(json.loads((out / "coverage.json").read_text())["valid_cases"], 0)
            self.assertEqual(json.loads((out / "failure_index.json").read_text()), [])

    def test_compile_cutout_reveal_and_multi_actor_value_evaluation(self):
        from scenario_evo.value import evaluate_result
        runtime = SuiteRuntime.__new__(SuiteRuntime)
        runtime.map = StraightMap()
        runtime.policy = policy_spec()
        route = [{"x": float(i), "y": 0.0, "z": 0.0, "yaw": 0.0} for i in range(171)]
        recipe = deterministic_recipes(1, 42, ["cutout_reveal"])[0]
        case = runtime.compile(recipe, route, "case_cutout", 42)
        self.assertEqual(case["schema"], "carla-test-case-v2")
        self.assertEqual([a["id"] for a in case["actors"]], ["obstacle", "occluder"])
        self.assertEqual(case["events"][1]["action"]["type"], "evade")
        validate_case(case)

        # Synthetic multi-actor trace where occluder evades at i=10 and exposes stationary obstacle
        trace = []
        for i in range(40):
            started = {"obstacle_holds": 0.0}
            if i >= 10:
                started["occluder_evades"] = 0.5
            obs_long = max(0.5, 16.0 - i * 0.35)
            occ_lat = 0.0 if i < 10 else min(3.5, (i - 10) * 0.15)
            trace.append({
                "time_s": round(i * 0.05, 4),
                "ego_speed_mps": 7.0,
                "clearance_proxy_m": max(0.0, obs_long - 4.5),
                "event_triggered": True,
                "started_events": started,
                "actors": {
                    "obstacle": {
                        "x": 38.0, "y": 0.0, "speed_mps": 0.0,
                        "longitudinal_m": obs_long, "lateral_m": 0.0,
                        "route_lateral_m": 0.0, "clearance_proxy_m": max(0.0, obs_long - 4.5),
                        "accel_world": {"x": 0.0, "y": 0.0}, "yaw_deg": 0.0,
                    },
                    "occluder": {
                        "x": 20.0 + i * 0.3, "y": occ_lat, "speed_mps": 6.0,
                        "longitudinal_m": 8.0, "lateral_m": occ_lat,
                        "route_lateral_m": occ_lat, "clearance_proxy_m": 3.5,
                        "accel_world": {"x": 0.0, "y": 1.2 if 10 <= i <= 25 else 0.0},
                        "yaw_deg": 0.0,
                    },
                },
            })
        result = {
            "trace": trace,
            "collision_events": [{"other_role_id": "obstacle", "other_type": "vehicle.tesla.model3"}],
            "ego_collision": True,
            "collision_time_s": 1.95,
        }
        verdict = evaluate_result(result, case)
        self.assertEqual(verdict["verdict"], "valuable")
        self.assertEqual(verdict["family"], "cutout_reveal")
        self.assertEqual(verdict["closing_source"], "projected_trajectory")



if __name__ == "__main__":
    unittest.main()
