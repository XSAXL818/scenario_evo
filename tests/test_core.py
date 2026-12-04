import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scenario_evo.agents import AgentTeam
from scenario_evo.domain import Scenario, intervene
from scenario_evo.pipeline import assess, run_pipeline
from scenario_evo.simulator import ToySimulator


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.sim = ToySimulator()

    def test_single_variable_controls(self):
        original = Scenario()
        for name, field in [("remove_lead_brake", "lead_brakes"), ("shorten_ego_reaction", "ego_reaction")]:
            control = intervene(original, name)
            changed = {key for key in original.to_dict() if original.to_dict()[key] != control.to_dict()[key]}
            self.assertEqual(changed, {field})
        self.assertEqual(original, Scenario())

    def test_delayed_braking_and_controls(self):
        scenario = Scenario()
        factual = self.sim.run(scenario)
        controls = {name: self.sim.run(intervene(scenario, name)) for name in ["remove_lead_brake", "shorten_ego_reaction"]}
        self.assertTrue(factual.collision)
        self.assertTrue(all(not value.collision for value in controls.values()))
        self.assertEqual(assess(factual, controls)["status"], "supported_in_this_setup")

    def test_reproducible_trajectories_and_nonnegative_speed(self):
        a, b = [self.sim.run(Scenario()) for _ in range(2)]
        self.assertEqual(a.trace, b.trace)
        self.assertTrue(all(row["ego_speed_mps"] >= 0 and row["lead_speed_mps"] >= 0 for row in a.trace))

    def test_no_brake_means_constant_gap(self):
        result = self.sim.run(Scenario(lead_brakes=False))
        self.assertFalse(result.collision)
        self.assertTrue(all(abs(row["gap_m"] - 16) < 1e-6 for row in result.trace))

    def test_invalid_scenario_rejected(self):
        for edit in [{"gap": -1}, {"gap": float("nan")}, {"dt": 0}, {"speed": True}, {"lead_brakes": 1}]:
            with self.assertRaises(ValueError):
                Scenario.from_dict({**Scenario().to_dict(), **edit})

    def test_constructor_cannot_ignore_scheduled_parameter(self):
        class Client:
            def ask(self, role, context):
                return {"scenario": Scenario().to_dict()}
        team = AgentTeam(Client())
        result = team.construct({}, Scenario().to_dict(), {"changes": {"ego_reaction": 0.3}})
        self.assertEqual(result.ego_reaction, 0.3)
        self.assertEqual(team.messages[-1]["source"], "deterministic_plan_constraints")

    def test_safe_factual_does_not_become_confirmed_failure(self):
        safe = self.sim.run(Scenario(gap=40, ego_reaction=0.2))
        self.assertFalse(safe.collision)
        self.assertEqual(assess(safe, {"a": safe, "b": safe})["status"], "not_supported_in_this_setup")

    def test_incomplete_rollout_cannot_support_mechanism(self):
        factual = self.sim.run(Scenario())
        control = self.sim.run(Scenario(lead_brakes=False))
        control.completed = False
        self.assertEqual(assess(factual, {"a": control, "b": control})["status"], "not_supported_in_this_setup")

    def test_pipeline_artifacts_and_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            rows = run_pipeline(AgentTeam(), self.sim, folder, rounds=2)
            self.assertEqual(sum(r["rollouts"] for r in rows), 6)
            memory = json.loads((folder / "memory.json").read_text(encoding="utf-8"))
            self.assertEqual(len(memory), 2)
            messages = json.loads((folder / "agent_messages.json").read_text(encoding="utf-8"))
            self.assertEqual(len(messages), 8)
            self.assertEqual(messages[0]["input"]["memory"], [])
            self.assertEqual(len(messages[4]["input"]["memory"]), 1)
            self.assertEqual(messages[4]["input"]["memory"][0]["round"], 1)
            self.assertTrue((folder / "report.md").exists())
            with self.assertRaises(FileExistsError):
                run_pipeline(AgentTeam(), self.sim, folder)

    def test_llm_four_roles_via_mocked_transport(self):
        from scenario_evo.llm import ChatClient
        answers = [
            {"hypothesis": "delayed braking", "mechanism_family": "delayed_response_to_lead_braking"},
            {"scenario": Scenario().to_dict()},
            {"hypothesis": "test response", "interventions": ["remove_lead_brake", "shorten_ego_reaction"]},
            {"action": "stop", "changes": {}, "reason": "end test"}]
        def respond(request, timeout):
            self.assertTrue(request.full_url.endswith("/chat/completions"))
            body = json.loads(request.data)
            self.assertEqual(body["model"], "test-model")
            self.assertNotIn("unit-test-secret", json.dumps(body))
            return io.BytesIO(json.dumps({"choices": [{"message": {
                "content": json.dumps(answers.pop(0))}}], "usage": {"total_tokens": 10}}).encode())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "LLM_API_KEY": "unit-test-secret", "LLM_MODEL": "test-model",
                "LLM_BASE_URL": "https://example.invalid/v1"}), patch("urllib.request.urlopen", side_effect=respond):
            client = ChatClient()
            folder = Path(tmp) / "llm_test"
            rows = run_pipeline(AgentTeam(client), self.sim, folder, rounds=3, mode="llm")
            self.assertEqual(len(rows), 1)
            self.assertEqual(len(client.records), 4)
            for path in folder.rglob("*.json"):
                self.assertNotIn("unit-test-secret", path.read_text(encoding="utf-8"))

    def test_bad_llm_json_fails_without_mock_fallback(self):
        from scenario_evo.llm import ChatClient
        payload = {"choices": [{"message": {"content": "not json"}}]}
        with patch.dict(os.environ, {"LLM_API_KEY": "test", "LLM_MODEL": "test-model"}), patch(
                "urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            with self.assertRaises(ValueError):
                ChatClient().ask("hypothesis", {})


if __name__ == "__main__":
    unittest.main()
