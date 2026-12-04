import copy
import unittest
from scenario_evo.branching import (ActionLifecycle, StopGate, compare_states,
    select_proposals, validate_proposal, proposal_signature)


def proposal(pid="restart", speed=4):
    return {"id": pid, "intent": "恢复交通并观察跟进", "observation_target": "实际通行后自车的响应",
            "commands": [{"actor": "lead", "after_s": 0, "action": {"type": "cruise", "speed_mps": speed}},
                         {"actor": "merging", "after_s": 0, "action": {"type": "follow", "speed_mps": speed}},
                         {"actor": "lead", "after_s": 4, "action": {"type": "hold"}}]}


class BranchingTests(unittest.TestCase):
    def test_rejects_ego_unknown_actions_and_conflicting_commands(self):
        for mutation in (lambda p: p["commands"][0].update(actor="ego"),
                         lambda p: p["commands"][0]["action"].update(type="teleport"),
                         lambda p: p["commands"].append(copy.deepcopy(p["commands"][0])),
                         lambda p: p["commands"][0].update(after_s=True)):
            p = proposal()
            mutation(p)
            with self.assertRaises(ValueError):
                validate_proposal(p, {"lead", "merging"}, 10)

    def test_distinct_execution_and_budget_defer(self):
        p1, p2, p3 = proposal(), proposal("slower", 2), proposal("faster", 5)
        duplicate = copy.deepcopy(p1)
        duplicate["id"] = "same_execution"
        duplicate["commands"][0]["action"]["type"] = "follow"
        self.assertEqual(proposal_signature(p1), proposal_signature(duplicate))
        selected, audit = select_proposals([p1, duplicate, p2, p3], {"lead", "merging"}, 10)
        self.assertEqual([p["id"] for p in selected], ["restart", "slower"])
        self.assertIn("deferred", [x["status"] for x in audit])
        self.assertIn("duplicate_executable_commands", [x["reason"] for x in audit])

    def test_lifecycle_does_not_release_when_reached_and_replaces(self):
        lifecycle = ActionLifecycle(proposal(), 10)
        states = {"lead": {"speed_mps": 0}, "merging": {"speed_mps": 0}}
        lifecycle.advance(10, states)
        self.assertEqual(len(lifecycle.applied), 2)
        states["lead"]["speed_mps"] = 4
        lifecycle.advance(11, states)
        self.assertEqual(lifecycle.active["lead"]["action"]["type"], "cruise")
        lifecycle.advance(14, states)
        self.assertEqual(lifecycle.active["lead"]["action"]["type"], "hold")
        self.assertIn("released", [x["state"] for x in lifecycle.log])
        lifecycle.finish(20)
        self.assertEqual(lifecycle.log[-1]["reason"], "observation_budget_end")

    def test_actions_on_same_control_tick_are_not_distinct(self):
        first = proposal()
        first['commands'][-1]['after_s'] = 4.01
        duplicate = copy.deepcopy(first)
        duplicate['id'] = 'renamed'
        duplicate['commands'][-1].update(after_s=4.05, action={'type': 'brake', 'value': 1.0})
        duplicate['commands'][0]['action']['speed_mps'] = 4.0
        selected, _ = select_proposals([first, duplicate], {'lead', 'merging'}, 10)
        self.assertEqual(len(selected), 1)
        first['commands'].append(duplicate['commands'][-1])
        with self.assertRaises(ValueError):
            validate_proposal(first, {'lead', 'merging'}, 10)

    def test_stop_gate_requires_dwell_and_complete_events(self):
        gate = StopGate(1)
        states = {"lead": {"speed_mps": 0}}
        self.assertFalse(gate.ready(0, 0, states, False))
        self.assertFalse(gate.ready(1, 0, states, True))
        self.assertTrue(gate.ready(2, 0, states, True))
        self.assertFalse(gate.ready(3, 2, states, True))
        self.assertFalse(gate.ready(4, 0, states, True))

    def test_fork_state_mismatch_detected(self):
        state = {"time_s": 8, "vehicles": {"ego": {"x": 1, "y": 2, "yaw_deg": 0, "speed_mps": 0}}}
        current = copy.deepcopy(state)
        current["vehicles"]["ego"]["x"] += 2
        self.assertFalse(compare_states(state, current)["within_tolerance"])
        self.assertTrue(compare_states(state, state)["within_tolerance"])


if __name__ == "__main__":
    unittest.main()
