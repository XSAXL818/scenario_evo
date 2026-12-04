"""生成器的搜索逻辑测试：用模拟的 run 验证扫描、二分与区间提取，不需要 CARLA。

真实实验中碰撞不是参数轴的单调函数（4 s 不撞、5 s 撞、6 s 不撞），
所以测试里也用一个"区间内才碰撞"的假世界，确保：
- 粗扫能定位到碰撞段；
- 二分从"失败点/通过点"收敛到边界；
- 两侧边界各自独立，不会被当成单调二分。
"""
import json
import unittest
from pathlib import Path

from scenario_evo.generator import Generator

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "outputs/cutin_batch/cases/case_000001/scenario.json"


class FakeGenerator(Generator):
    """Collides only inside a band, like the real cut_in axis did."""

    def __init__(self, band, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.band = band
        self.calls = []

    def build(self, trigger_at):
        return {"id": f"fake_{trigger_at:g}", "trigger_at_s": trigger_at}

    def run(self, trigger_at):
        self.calls.append(trigger_at)
        inside = self.band[0] <= trigger_at <= self.band[1]
        record = {"trigger_at_s": trigger_at, "collision": inside,
                  "verdict": "valuable" if inside else "not_a_failure",
                  "gap_m": 12.7 if inside else 20.0,
                  "required_decel_mps2": 1.2 if inside else 1.0}
        self.runs.append(record)
        return record


@unittest.skipUnless(TEMPLATE.is_file(), "需要 cut_in 模板案例")
class GeneratorSearchTests(unittest.TestCase):
    def make(self, band=(4.6, 5.4), lo=2.0, hi=10.0):
        return FakeGenerator(band, TEMPLATE, policy_behavior="normal",
                             out_dir=ROOT / "outputs" / "test_generated", verbose=False)

    def test_plan_is_inclusive_and_evenly_spaced(self):
        generator = self.make()
        values = generator.plan(2.0, 10.0, 5)
        self.assertEqual(values, [2.0, 4.0, 6.0, 8.0, 10.0])

    def test_scan_finds_the_colliding_samples(self):
        generator = self.make()
        records = generator.scan(2.0, 10.0, 9)
        colliding = [record["trigger_at_s"] for record in records if record["collision"]]
        self.assertTrue(colliding)

    def test_refine_edge_converges_to_the_band_edge(self):
        generator = self.make(band=(4.6, 5.4))
        failing, passing = generator.refine_edge(6.0, 4.0, tolerance=0.05, max_iter=10)
        self.assertTrue(generator.band[0] <= failing <= generator.band[0] + 0.1
                        or generator.band[1] - 0.1 <= failing <= generator.band[1])
        self.assertTrue(failing > passing)

    def test_search_reports_a_band_with_both_edges(self):
        generator = self.make(band=(4.6, 5.4))
        summary = generator.search(2.0, 10.0, 9)
        self.assertEqual(summary["schema"], "generator-search-v1")
        self.assertGreaterEqual(summary["collisions"], 1)
        self.assertEqual(len(summary["bands"]), 1)
        band = summary["bands"][0]
        self.assertIsNotNone(band["left_fail"])
        self.assertIsNotNone(band["right_fail"])
        self.assertLess(band["left_fail"], band["right_fail"])

    def test_search_writes_its_summary(self):
        generator = self.make()
        generator.search(2.0, 10.0, 5)
        target = ROOT / "outputs" / "test_generated" / "search.json"
        self.assertTrue(target.is_file())
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["policy_behavior"], "normal")

    def test_no_collision_means_no_band(self):
        generator = self.make(band=(100.0, 200.0))
        summary = generator.search(2.0, 10.0, 5)
        self.assertEqual(summary["collisions"], 0)
        self.assertEqual(summary["bands"], [])


if __name__ == "__main__":
    unittest.main()


class FailingGenerator(FakeGenerator):
    """Every run fails, like the AttributeError that silently produced "no failures"."""

    def run(self, trigger_at):
        self.calls.append(trigger_at)
        record = {"trigger_at_s": trigger_at, "ok": False, "verdict": "no_result",
                  "collision": False, "error": "AttributeError"}
        self.runs.append(record)
        return record


class GeneratorErrorAccountingTests(unittest.TestCase):
    def test_broken_pipeline_is_not_reported_as_no_failure(self):
        generator = FailingGenerator((4.6, 5.4), TEMPLATE, policy_behavior="normal",
                                     out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        summary = generator.search(2.0, 6.0, 3)
        self.assertEqual(summary["errors"], summary["scanned"])
        self.assertFalse(summary["conclusive"])
        self.assertEqual(summary["collisions"], 0)

    def test_missing_result_file_counts_as_an_error(self):
        generator = FakeGenerator((4.6, 5.4), TEMPLATE, policy_behavior="normal",
                                  out_dir=ROOT / "outputs" / "test_generated", verbose=False)

        def broken(trigger_at):
            generator.calls.append(trigger_at)
            record = {"trigger_at_s": trigger_at, "ok": False, "verdict": "no_result",
                      "collision": False, "error": "missing_result_json"}
            generator.runs.append(record)
            return record

        generator.run = broken
        summary = generator.search(2.0, 6.0, 3)
        self.assertFalse(summary["conclusive"])

    def test_healthy_pipeline_is_conclusive(self):
        generator = FakeGenerator((4.6, 5.4), TEMPLATE, policy_behavior="normal",
                                  out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        summary = generator.search(2.0, 6.0, 3)
        self.assertEqual(summary["errors"], 0)
        self.assertTrue(summary["conclusive"])


@unittest.skipUnless(TEMPLATE.is_file(), "需要 cut_in 模板案例")
class GeneratorStrategyAndGuidanceTests(unittest.TestCase):
    """验证等预算搜索策略（guided/grid/random）、参数轴泛化与连续引导加密。"""

    def test_recipe_parameter_axis_updates_and_clamps_bounds(self):
        gen = Generator(TEMPLATE, policy_behavior="normal", axis="npc_speed",
                        out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        case = gen.build(9.5)
        self.assertEqual(case["recipe"]["parameters"]["npc_speed"], 9.5)
        # Out-of-bounds value is clamped to cut_in's npc_speed range (4, 14)
        clamped = gen.build(99.0)
        self.assertEqual(clamped["recipe"]["parameters"]["npc_speed"], 14.0)

    def test_equal_budget_strategies_respect_budget_and_emit_discovery_curve(self):
        for strategy in ("guided", "grid", "random"):
            gen = FakeGenerator((4.6, 5.4), TEMPLATE, policy_behavior="normal",
                                out_dir=ROOT / "outputs" / "test_generated", verbose=False)
            summary = gen.search(2.0, 10.0, steps=5, strategy=strategy, budget=7, seed=123)
            self.assertEqual(summary["strategy"], strategy)
            self.assertTrue(summary["guidance_only"])
            self.assertLessEqual(summary["total_evaluations"], 7)
            self.assertEqual(len(summary["discovery_curve"]), summary["total_evaluations"])

    def test_guidance_assists_coarse_scan_when_narrow_band_is_missed(self):
        # Narrow band (5.3, 5.7) is missed by a 4-step coarse grid on [2, 8] -> [2, 4, 6, 8],
        # but peak danger_score at x=6.0 guides a half-step probe at x=5.0 and x=7.0 or around 6.0.
        class GuidedFakeGenerator(FakeGenerator):
            def run(self, val):
                self.calls.append(val)
                inside = self.band[0] <= val <= self.band[1]
                dist = min(abs(val - self.band[0]), abs(val - self.band[1]))
                score = 1.5 if inside else 1.0 / (1.0 + dist)
                rec = {
                    "trigger_at_s": val, "axis_value": val, "ok": True,
                    "collision": inside,
                    "verdict": "valuable" if inside else "not_a_failure",
                    "defect_class": "decision_limited" if inside else None,
                    "signature": ["cut_in", "tesla", "decision_limited", "0-25%", "<10"] if inside else None,
                    "guidance": {"guidance_only": True, "min_clearance_m": 0.0 if inside else dist,
                                 "danger_score": score},
                }
                self.runs.append(rec)
                return rec

        # Coarse grid on [2, 8] with 4 steps hits [2.0, 4.0, 6.0, 8.0].
        # Band is [4.8, 5.2], so coarse scan misses it, but x=4.0/6.0 have highest danger_score
        # and half-step probes at 5.0 hit the band!
        gen = GuidedFakeGenerator((4.8, 5.2), TEMPLATE, policy_behavior="normal",
                                  out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        summary = gen.search(2.0, 8.0, steps=4, strategy="guided", budget=10)
        self.assertGreaterEqual(summary["valuable"], 1)
        self.assertEqual(summary["first_valuable_step"], 6)

    def test_build_multi_and_search_2d_refine_coupled_boundary(self):
        class Fake2DGenerator(Generator):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.point_calls = []

            def run_point(self, point_dict):
                x = float(point_dict[self.axis])
                y = float(point_dict["npc_speed"])
                self.point_calls.append((x, y))
                # Coupled diagonal failure region: x + 0.5 * y >= 10.5
                inside = (x + 0.5 * y) >= 10.5
                self_ind = (x + 0.5 * y) >= 12.2
                dc = ("self_induced_unavoidable" if self_ind else "decision_limited") if inside else None
                rec = {
                    "point": {self.axis: x, "npc_speed": y},
                    "x": x, "y": y,
                    "ok": True,
                    "collision": inside,
                    "verdict": "valuable" if inside else "not_a_failure",
                    "defect_class": dc,
                    "required_decel_mps2": 9.5 if self_ind else (2.4 if inside else None),
                    "signature": ["cut_in", "tesla", dc, "25-50%", "<10"] if inside else None,
                    "guidance": {"guidance_only": True, "min_clearance_m": 0.0 if inside else 2.5,
                                 "danger_score": 1.5 if inside else 0.4},
                }
                self.runs.append(rec)
                return rec

        gen = Fake2DGenerator(TEMPLATE, policy_behavior="normal", axis="trigger_at_s",
                              out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        case = gen.build_multi({"trigger_at_s": 7.2, "npc_speed": 6.5})
        self.assertEqual(case["trigger_at_s"], 7.2)
        self.assertEqual(case["recipe"]["parameters"]["npc_speed"], 6.5)

        summary = gen.search_2d(5.0, 8.0, 3, "npc_speed", 4.0, 10.0, 3, budget=13)
        self.assertEqual(summary["schema"], "scenario-search-2d-v1")
        self.assertEqual(summary["total_evaluations"], 13)
        # 3x3 coarse = 9, so 4 adaptive boundary refinements ran
        self.assertGreater(len(gen.point_calls), 9)
        self.assertGreaterEqual(summary["valuable_count"], 4)
        self.assertIn("decision_limited", summary["defect_classes"])
        self.assertIn("self_induced_unavoidable", summary["defect_classes"])

    def test_build_multi_supports_queue_occupy_and_cutin_online_axes(self):
        tpl_path = ROOT / "outputs/search_queue_occupy_normal/runs/gen_normal_side14/cases/online_case/scenario.json"
        if not tpl_path.is_file():
            self.skipTest("queue_occupy template not present on disk")
        gen = Generator(tpl_path, policy_behavior="normal", axis="side_spawn_distance",
                        out_dir=ROOT / "outputs" / "test_generated", verbose=False)
        case = gen.build_multi({"side_spawn_distance": 13.0, "side_merge_delay": 0.35, "side_speed": 5.5})
        self.assertEqual(case["recipe"]["family"], "queue_occupy")
        self.assertEqual(case["side_spawn_distance"], 13.0)
        self.assertEqual(case["side_merge_delay"], 0.35)
        self.assertEqual(case["recipe"]["parameters"]["side_speed"], 5.5)
        side_actor = next(a for a in case["actors"] if a["id"] == "side")
        self.assertEqual(side_actor["cruise_speed_mps"], 5.5)
        merge_ev = next(e for e in case["events"] if e["actor"] == "side")
        self.assertEqual(merge_ev["trigger"]["delay_s"], 0.35)



