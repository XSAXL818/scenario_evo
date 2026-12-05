"""P2-M1：SUT 抽象层的单元测试（无需 CARLA）。"""
import unittest
from types import SimpleNamespace as NS

from scenario_evo.sut import (
    SUT_NAMES, CallableSUT, CarlaBehaviorSUT, LatAwareBehaviorSUT, SpeedingBehaviorSUT,
    detect_lateral_intrusion, filter_occluded_vehicles, make_sut, policy_spec,
    sut_from_policy,
)


class LegacySpecCompatibilityTests(unittest.TestCase):
    """默认参数下必须与历史 policy_spec 字节级一致，否则 v1 历史用例全部失效。"""

    def test_default_spec_is_byte_identical_to_legacy(self):
        from scenario_evo.suite_runtime import policy_spec as legacy
        for behavior in ("cautious", "normal", "aggressive"):
            for perception in ("ground_truth", "los_occluded"):
                sut = CarlaBehaviorSUT(behavior=behavior, perception=perception)
                self.assertEqual(sut.spec(), legacy(behavior, perception),
                                 msg="%s/%s" % (behavior, perception))

    def test_module_level_policy_spec_matches_legacy(self):
        from scenario_evo.suite_runtime import policy_spec as legacy
        for perception in ("ground_truth", "los_occluded"):
            self.assertEqual(policy_spec("normal", perception),
                             legacy("normal", perception))

    def test_suite_runtime_still_exposes_legacy_names(self):
        from scenario_evo.suite_runtime import filter_occluded_vehicles as rt_filter
        from scenario_evo.suite_runtime import policy_spec as rt_spec
        self.assertTrue(callable(rt_filter))
        self.assertTrue(callable(rt_spec))


class ExtendedSpecTests(unittest.TestCase):
    """非默认适配器必须产出独立 name 与纳入 sut.py 哈希的指纹。"""

    def test_override_changes_spec_and_embeds_sut_hash(self):
        base = CarlaBehaviorSUT("normal", "ground_truth")
        over = CarlaBehaviorSUT("normal", "ground_truth", target_speed_kph=90.0,
                               ignore_speed_limit=True)
        self.assertNotEqual(base.spec()["source_sha256"], over.spec()["source_sha256"])
        self.assertEqual(over.spec()["target_speed_kph"], 90.0)
        self.assertTrue(over.spec()["ignore_speed_limit"])
        self.assertIn("sut_source_sha256", over.spec())

    def test_sut_names_are_mutually_distinct(self):
        specs = [CarlaBehaviorSUT("normal").spec(),
                 SpeedingBehaviorSUT().spec(),
                 LatAwareBehaviorSUT().spec()]
        names = [s["name"] for s in specs]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[1], "SpeedingBehaviorAgent")
        self.assertEqual(names[2], "LatAwareBehaviorAgent")
        self.assertIn("SpeedingBehaviorAgent", SUT_NAMES)
        self.assertIn("LatAwareBehaviorAgent", SUT_NAMES)

    def test_spec_hashes_are_stable_across_instances(self):
        a = LatAwareBehaviorSUT("normal").spec()
        b = LatAwareBehaviorSUT("normal").spec()
        self.assertEqual(a, b)

    def test_parameters_are_recorded_and_distinguish_the_case(self):
        """阈值参数记在 spec() 字段里；source_sha256 只承载代码溯源（agents + sut.py）。

        两个阈值不同的 LatAware 实例共享同一份代码指纹，但完整 spec 不同，
        因此 run() 的 `case["policy"] != sut.spec()` 全字典比较仍能拒绝错配。
        """
        a = LatAwareBehaviorSUT("normal").spec()
        b = LatAwareBehaviorSUT("normal", brake_level=0.5).spec()
        self.assertEqual(a["source_sha256"], b["source_sha256"])   # 代码未变
        self.assertNotEqual(a["brake_level"], b["brake_level"])     # 配置已变
        self.assertNotEqual(a, b)                                   # 全字典可区分

    def test_policy_mismatch_is_detectable_before_running(self):
        # run() 用 case["policy"] != sut.spec() 拒绝错配；此处验证该比较本身有效。
        case_policy = CarlaBehaviorSUT("normal").spec()
        wrong = SpeedingBehaviorSUT().spec()
        self.assertNotEqual(case_policy, wrong)
        self.assertEqual(case_policy, sut_from_policy(case_policy).spec())


class LateralIntrusionTests(unittest.TestCase):
    """纯几何横向切入判据（自车前向 +y 时：dx=+y、dy=-x）。"""

    ego = NS(x=0.0, y=0.0)
    fwd = (0.0, 1.0)

    def _intrudes(self, npc_xy, vel_xy, **kw):
        return detect_lateral_intrusion(
            self.ego, self.fwd, NS(x=npc_xy[0], y=npc_xy[1]),
            NS(x=vel_xy[0], y=vel_xy[1]), **kw)

    def test_inward_lateral_motion_triggers(self):
        self.assertTrue(self._intrudes((2.5, 10.0), (-0.5, 0.0)))

    def test_outward_lateral_motion_does_not_trigger(self):
        self.assertFalse(self._intrudes((2.5, 10.0), (0.5, 0.0)))

    def test_vehicle_behind_does_not_trigger(self):
        self.assertFalse(self._intrudes((2.5, -10.0), (-0.5, 0.0)))

    def test_outside_longitudinal_window_does_not_trigger(self):
        self.assertFalse(self._intrudes((2.5, 25.0), (-0.5, 0.0)))

    def test_too_far_laterally_does_not_trigger(self):
        self.assertFalse(self._intrudes((6.0, 10.0), (-0.5, 0.0)))

    def test_slow_lateral_motion_does_not_trigger(self):
        self.assertFalse(self._intrudes((2.5, 10.0), (-0.1, 0.0)))

    def test_lateral_distance_boundary_is_inclusive(self):
        self.assertTrue(self._intrudes((4.2, 10.0), (-0.5, 0.0)))
        self.assertFalse(self._intrudes((4.21, 10.0), (-0.5, 0.0)))

    def test_lateral_speed_boundary_is_inclusive(self):
        self.assertTrue(self._intrudes((2.5, 10.0), (-0.35, 0.0)))
        self.assertFalse(self._intrudes((2.5, 10.0), (-0.34, 0.0)))

    def test_custom_window_is_respected(self):
        self.assertFalse(self._intrudes((2.5, 10.0), (-0.5, 0.0), long_window_m=(0.0, 5.0)))
        self.assertTrue(self._intrudes((2.5, 10.0), (-0.5, 0.0), long_window_m=(5.0, 22.0)))


class FactoryAndCallableTests(unittest.TestCase):
    def test_make_sut_dispatches_by_name(self):
        self.assertIsInstance(make_sut("BehaviorAgent"), CarlaBehaviorSUT)
        self.assertIsInstance(make_sut("SpeedingBehaviorAgent"), SpeedingBehaviorSUT)
        self.assertIsInstance(make_sut("LatAwareBehaviorAgent"), LatAwareBehaviorSUT)

    def test_make_sut_rejects_unknown_name(self):
        with self.assertRaises(ValueError):
            make_sut("NoSuchAgent")

    def test_sut_from_policy_round_trip(self):
        for sut in (CarlaBehaviorSUT("cautious", "los_occluded"),
                    CarlaBehaviorSUT("normal", target_speed_kph=60.0),
                    SpeedingBehaviorSUT(),
                    LatAwareBehaviorSUT("aggressive", brake_level=0.7)):
            spec = sut.spec()
            self.assertEqual(sut_from_policy(spec).spec(), spec,
                             msg=spec.get("name"))

    def test_sut_from_policy_rejects_callable(self):
        with self.assertRaises(ValueError):
            sut_from_policy({"name": "CallableSUT"})

    def test_callable_sut_delegates(self):
        calls = []
        sut = CallableSUT("MockSUT",
                          step_fn=lambda **kw: calls.append(kw) or "CTRL",
                          done_fn=lambda: True,
                          config={"k": 1})
        self.assertEqual(sut.step(0.0, None, None, {}), "CTRL")
        self.assertEqual(len(calls), 1)
        self.assertTrue(sut.done())
        spec = sut.spec()
        self.assertEqual(spec["name"], "MockSUT")
        self.assertEqual(spec["config"], {"k": 1})

    def test_callable_sut_requires_callable_step(self):
        with self.assertRaises(ValueError):
            CallableSUT("Bad", step_fn=None)


class OcclusionFilterExportTests(unittest.TestCase):
    """filter_occluded_vehicles 迁移后行为不变（原实现逐字搬迁）。"""

    def _veh(self, vid, x, y, ext_y=0.9):
        return NS(id=vid, get_location=lambda: NS(x=x, y=y),
                  bounding_box=NS(extent=NS(x=2.3, y=ext_y)))

    def test_blocker_hides_target_behind_it(self):
        ego, fwd = NS(x=0.0, y=0.0), (0.0, 1.0)
        blocker, target = self._veh(1, 0.2, 10.0), self._veh(2, -0.3, 30.0)
        visible = filter_occluded_vehicles(ego, fwd, [blocker, target])
        self.assertEqual([v.id for v in visible], [1])

    def test_lateral_offset_reveals_target(self):
        ego, fwd = NS(x=0.0, y=0.0), (0.0, 1.0)
        blocker, target = self._veh(1, 6.0, 10.0), self._veh(2, 0.0, 30.0)
        visible = filter_occluded_vehicles(ego, fwd, [blocker, target])
        self.assertEqual(sorted(v.id for v in visible), [1, 2])


if __name__ == "__main__":
    unittest.main()
