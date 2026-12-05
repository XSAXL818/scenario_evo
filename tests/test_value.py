"""场景价值判据的测试。

核心：有价值 = 主车失败 ∧ 完美驾驶员可解 ∧ 物理自洽。
状态机把四种组合固定下来，避免日后"为了让某个场景入选"而悄悄放宽口径。
"""
import math
import unittest

from scenario_evo.value import (CRITERION_VERSION, admissible_solvability, effective_gap, lateral_escape, lateral_maneuver_time, search_guidance, solvability, steering_threshold_closing_speed, COMFORTABLE_DECEL_MPS2, PHYSICAL_LIMITS, braking_distance, classify, classify_defect, closing_speed, evaluate, evaluate_result, failure_from_events, motion_consistency, required_decel_to_avoid, required_decel_to_stop,
                                headway_s, physically_consistent, reference_solvable)


class KinematicsTests(unittest.TestCase):
    def test_stopping_distance_matches_kinematics(self):
        # v^2 / 2a: 20 m/s at 8 m/s^2 -> 25 m
        self.assertAlmostEqual(braking_distance(20.0, 8.0), 25.0, places=6)

    def test_required_decel_is_the_inverse(self):
        self.assertAlmostEqual(required_decel_to_stop(20.0, 25.0), 8.0, places=6)

    def test_zero_gap_needs_infinite_deceleration(self):
        self.assertTrue(math.isinf(required_decel_to_stop(10.0, 0.0)))

    def test_headway_reports_none_when_not_closing(self):
        self.assertIsNone(headway_s(10.0, 5.0, 5.0))
        self.assertAlmostEqual(headway_s(10.0, 5.0, 0.0), 2.0)


class SolvabilityTests(unittest.TestCase):
    def test_generous_gap_is_solvable(self):
        solvable, required, limit = reference_solvable(10.0, 40.0)
        self.assertTrue(solvable)
        self.assertLess(required, limit)

    def test_tight_gap_is_not_solvable_even_for_a_perfect_driver(self):
        # 20 m/s with only 10 m of free space needs 20 m/s^2, well past the 8 m/s^2 limit.
        solvable, required, limit = reference_solvable(20.0, 10.0)
        self.assertFalse(solvable)
        self.assertGreater(required, limit)

    def test_boundary_moves_out_by_the_actuation_lag(self):
        # At the idealised stopping distance the run is now *not* solvable: the lag eats v*tau of
        # the gap first. It becomes solvable only once that much extra room exists.
        limit = PHYSICAL_LIMITS["decel_mps2"]
        lag = PHYSICAL_LIMITS["actuation_lag_s"]
        ideal = braking_distance(20.0, limit)
        self.assertFalse(reference_solvable(20.0, ideal)[0])
        self.assertTrue(reference_solvable(20.0, ideal + 20.0 * lag + 0.5)[0])


class PhysicalConsistencyTests(unittest.TestCase):
    def test_within_envelope_is_consistent(self):
        self.assertTrue(physically_consistent(2.0, 6.0)[0])

    def test_instant_swerve_is_rejected(self):
        consistent, reason = physically_consistent(opponent_lat_accel_mps2=12.0)
        self.assertFalse(consistent)
        self.assertIn("横向", reason)

    def test_absurd_braking_is_rejected(self):
        consistent, reason = physically_consistent(opponent_decel_mps2=30.0)
        self.assertFalse(consistent)
        self.assertIn("减速度", reason)


class VerdictTests(unittest.TestCase):
    def test_failure_with_a_solution_is_the_only_valuable_state(self):
        self.assertEqual(classify(True, True)[0], "valuable")

    def test_failure_without_a_solution_is_not_a_test(self):
        verdict, why = classify(True, False)
        self.assertEqual(verdict, "invalid_unavoidable")
        self.assertIn("完美驾驶员", why)

    def test_no_failure_is_uninformative(self):
        self.assertEqual(classify(False, True)[0], "not_a_failure")

    def test_unphysical_dominates_everything(self):
        self.assertEqual(classify(True, True, consistent=False)[0], "invalid_unphysical")


class ReportTests(unittest.TestCase):
    def test_sudden_cut_in_at_short_headway_can_still_be_valuable(self):
        # A background car cuts in leaving 12 m at 14 m/s: a perfect driver needs 12.25 m/s^2 and
        # cannot stop, so this is invalid regardless of how badly the ego did.
        tight = evaluate(True, 14.0, 12.0)
        self.assertEqual(tight["verdict"], "invalid_unavoidable")

        # Leaving 20 m at 14 m/s needs 4.9 m/s^2 -> a perfect driver manages, the ego did not,
        # which is exactly a defect-bearing test case.
        workable = evaluate(True, 14.0, 20.0)
        self.assertEqual(workable["verdict"], "valuable")
        # 196/(2*(20 - 14*0.2)) = 5.698 with the actuation lag included.
        self.assertAlmostEqual(workable["required_decel_mps2"], 5.698, places=3)
        self.assertGreater(workable["headroom"], 0)

    def test_report_is_self_describing(self):
        report = evaluate(True, 14.0, 20.0, opponent_lat_accel_mps2=2.5)
        for key in ("verdict", "ego_failed", "reference_solvable",
                    "physically_consistent", "required_decel_mps2", "decel_limit_mps2"):
            self.assertIn(key, report)
        self.assertAlmostEqual(headway_s(20.0, 14.0, 0.0), round(20 / 14, 3))


if __name__ == "__main__":
    unittest.main()


class EventBasedFailureTests(unittest.TestCase):
    """失败只能来自可观测事件，不能来自 severity/RSS/TTC。"""

    def test_clean_run_is_not_a_failure(self):
        result = {"collision_events": [], "ego_collision": False,
                  "rule": {"crossed_while_red": False}, "stagnation": {"ego_progress_m": 8.2}}
        self.assertEqual(failure_from_events(result), (False, []))

    def test_severity_alone_is_ignored(self):
        result = {"collision_events": [], "ego_collision": False,
                  "failure_evaluation": {"severity": "safety_critical"},
                  "failure_labels": ["safety_critical"],
                  "stagnation": {"ego_progress_m": 8.2}}
        self.assertEqual(failure_from_events(result), (False, []))

    def test_collision_is_a_failure(self):
        result = {"collision_events": [{"other_role_id": "ego"}], "ego_collision": True}
        failed, reasons = failure_from_events(result)
        self.assertTrue(failed)
        self.assertIn("collision", reasons)

    def test_red_light_is_a_failure(self):
        result = {"collision_events": [], "rule": {"crossed_while_red": True}}
        failed, reasons = failure_from_events(result)
        self.assertTrue(failed)
        self.assertIn("red_light_violation", reasons)

    def test_stuck_is_not_a_failure(self):
        # criteria.stagnation says stagnation is a validity signal, not a failure. Counting it as
        # one turned correct yielding into a manufactured defect.
        result = {"collision_events": [], "stagnation": {"ego_progress_m": 0.2}}
        failed, reasons = failure_from_events(result)
        self.assertFalse(failed)
        self.assertNotIn("stuck", reasons)

    def test_missing_progress_data_does_not_count_as_stuck(self):
        result = {"collision_events": [], "stagnation": {"ego_progress_m": None}}
        self.assertEqual(failure_from_events(result), (False, []))

    def test_result_verdict_uses_events_not_severity(self):
        result = {"trace": [{"event_triggered": True, "ego_speed_mps": 12.0,
                             "clearance_proxy_m": 30.0}],
                  "collision_events": [], "ego_collision": False,
                  "failure_evaluation": {"severity": "safety_critical"},
                  "stagnation": {"ego_progress_m": 9.0}}
        verdict = evaluate_result(result, {"recipe": {"family": "lead_brake"}})
        self.assertEqual(verdict["verdict"], "not_a_failure")
        self.assertEqual(verdict["failure_reasons"], [])


class MotionConsistencyTests(unittest.TestCase):
    """对手横向运动必须落在车辆包络内，否则场景无效。"""

    @staticmethod
    def rows(lateral_values, dt=0.05):
        return [{"time_s": i * dt, "npc_lateral_m": value}
                for i, value in enumerate(lateral_values)]

    def test_smooth_lane_change_is_consistent(self):
        # A 3.5 m lane change over 3 s has a cosine profile peak of 1.75*(pi/3)^2 = 1.92 m/s^2,
        # inside the envelope. (Over 1.5 s it would need 7.7 m/s^2, which is why the duration
        # matters: the same shift can be physical or not depending on how long it takes.)
        import math
        values = [3.5 * 0.5 * (1 + math.cos(math.pi * min(1.0, i / 60.0))) for i in range(80)]
        report = motion_consistency(self.rows(values))
        self.assertTrue(report["available"])
        self.assertIs(report["consistent"], True)
        self.assertLess(report["max_lateral_accel_mps2"], 3.0)

    def test_teleport_into_the_lane_is_inconsistent(self):
        # One frame jumps the full lane width: that is not a lane change, it is a teleport.
        values = [3.5] * 10 + [0.0] + [0.0] * 10
        report = motion_consistency(self.rows(values))
        self.assertIs(report["consistent"], False)
        self.assertIn("跳变", report["why"])

    def test_missing_lateral_series_is_unknown_not_true(self):
        report = motion_consistency([{"time_s": 0.0}])
        self.assertFalse(report["available"])
        self.assertIsNone(report["consistent"])

    def test_unphysical_insertion_invalidates_the_scenario(self):
        jumpy = self.rows([3.5] * 10 + [0.0] * 20)
        result = {"trace": [{"event_triggered": True, "ego_speed_mps": 7.0,
                             "clearance_proxy_m": 13.0}] + jumpy,
                  "collision_events": [{"other_role_id": "npc"}],
                  "ego_collision": True}
        verdict = evaluate_result(result, {"recipe": {"family": "cut_in"}, "dt": 0.05})
        self.assertEqual(verdict["verdict"], "invalid_unphysical")


class ContactMarginTests(unittest.TestCase):
    """碰撞冲量不是控制输入：接触帧及其前一帧不得参与横向一致性判定。"""

    @staticmethod
    def build_result(lateral_series, contact_s, dt=0.05):
        trace = [{"time_s": round(i * dt, 4), "npc_lateral_m": value,
                  "event_triggered": i > 5,
                  "ego_speed_mps": 7.0, "clearance_proxy_m": 13.0}
                 for i, value in enumerate(lateral_series)]
        return {"trace": trace, "collision_time_s": contact_s,
                "collision_events": [{"other_role_id": "npc"}], "ego_collision": True}

    def test_impulse_at_contact_does_not_invalidate_a_smooth_manoeuvre(self):
        dt = 0.05
        # Cosine easing, 3 s lane change: smooth second derivative (peak 1.92 m/s^2).
        import math
        series = [3.5 * 0.5 * (1 + math.cos(math.pi * min(1.0, i / 60.0))) for i in range(120)]
        series[79] = series[78] + 1.5          # violent jump exactly at contact
        result = self.build_result(series, contact_s=79 * dt)
        verdict = evaluate_result(result, {"recipe": {"family": "cut_in"}, "dt": dt})
        motion = verdict.get("motion") or {}
        self.assertEqual(verdict["verdict"], "valuable")
        self.assertIs(motion.get("consistent"), True)
        self.assertLess(motion.get("max_lateral_accel_mps2"), 3.0)

    def test_real_violent_swerve_before_contact_is_still_rejected(self):
        dt = 0.05
        # Cosine easing, 3 s lane change: smooth second derivative (peak 1.92 m/s^2).
        import math
        series = [3.5 * 0.5 * (1 + math.cos(math.pi * min(1.0, i / 60.0))) for i in range(120)]
        series[40] = series[39] - 2.5          # teleport well before contact
        result = self.build_result(series, contact_s=79 * dt)
        verdict = evaluate_result(result, {"recipe": {"family": "cut_in"}, "dt": dt})
        self.assertEqual(verdict["verdict"], "invalid_unphysical")


class DefectClassTests(unittest.TestCase):
    """缺陷分类只有一个定义处；两个报告曾用不同阈值给出不同标签。"""

    def test_thresholds_are_the_documented_ones(self):
        self.assertEqual(COMFORTABLE_DECEL_MPS2, 4.0)

    def test_below_comfortable_braking_is_a_decision_defect(self):
        self.assertEqual(classify_defect(2.014)["class"], "decision_limited")
        self.assertEqual(classify_defect(3.99)["class"], "decision_limited")

    def test_between_comfortable_and_limit_is_an_actuation_defect(self):
        self.assertEqual(classify_defect(4.0)["class"], "actuation_limited")
        self.assertEqual(classify_defect(8.0)["class"], "actuation_limited")

    def test_above_the_limit_is_unavoidable(self):
        self.assertEqual(classify_defect(8.01)["class"], "unavoidable")

    def test_missing_value_is_unknown_not_a_guess(self):
        self.assertEqual(classify_defect(None)["class"], "unknown")

    def test_reason_is_readable(self):
        verdict = classify_defect(2.014)
        self.assertIn("2.01", verdict["why"])
        self.assertIn("没及时反应", verdict["why"])


class ClosingSpeedTests(unittest.TestCase):
    """危险物前行时，主车只需消除闭合速度，不必停下。"""

    def test_stationary_opponent_pays_the_actuation_lag(self):
        # The lag consumes closing*0.2 = 4 m of the 25 m, so the usable gap is 21 m:
        # 400/(2*21) = 9.52, not the idealised 8.0. The old formula was optimistic.
        self.assertAlmostEqual(required_decel_to_avoid(20.0, 25.0, 0.0), 400.0 / 42.0, places=6)
        self.assertAlmostEqual(required_decel_to_avoid(20.0, 25.0, None), 400.0 / 42.0, places=6)
        self.assertGreater(required_decel_to_avoid(20.0, 25.0, 0.0),
                           required_decel_to_stop(20.0, 25.0))

    def test_moving_opponent_needs_less_braking(self):
        # Closing 10 m/s over 25 m, usable 25 - 10*0.2 = 23 m: 100/(2*23) = 2.17.
        self.assertAlmostEqual(required_decel_to_avoid(20.0, 25.0, 10.0), 100.0 / 46.0, places=6)

    def test_opponent_pulling_away_needs_no_braking(self):
        self.assertEqual(closing_speed(7.0, 9.0), 0.0)
        self.assertEqual(required_decel_to_avoid(7.0, 6.0, 9.0), 0.0)

    def test_opponent_approaching_increases_the_demand(self):
        # Oncoming traffic: 10 m/s ego, 5 m/s towards it -> closing 15.
        self.assertAlmostEqual(closing_speed(10.0, -5.0), 15.0, places=9)

    def test_the_recorded_case_flips_class_with_the_closing_speed(self):
        # Real numbers from branch_retrieval_audit_v1/knowledge_base: ego 7.254, opponent 2.958,
        # gap 6.024. The stationary formula gives 4.37 (actuation_limited); the correct one 1.53.
        stationary = required_decel_to_avoid(7.254, 6.024, None)
        closing = required_decel_to_avoid(7.254, 6.024, 2.958)
        # With the actuation lag the demand rises: 52.6/(2*(6.024-1.451))=5.75 and
        # 18.45/(2*(6.024-0.859))=3.57. Both stay under the 8 m/s² limit, so both are solvable;
        # they differ in headroom, which is the number a reviewer should look at.
        self.assertAlmostEqual(stationary, 5.753, delta=0.01)
        self.assertAlmostEqual(closing, 1.787, delta=0.01)
        self.assertEqual(classify_defect(stationary)["class"], "actuation_limited")
        self.assertEqual(classify_defect(closing)["class"], "decision_limited")


class ActuationLagTests(unittest.TestCase):
    """执行滞后必须进入判据：8 m/s² 不是瞬时建立的。"""

    def test_effective_gap_subtracts_the_lag_distance(self):
        self.assertAlmostEqual(effective_gap(25.0, 20.0), 25.0 - 20.0 * 0.2, places=6)

    def test_lag_makes_a_borderline_case_unsolvable(self):
        # 12 m/s with 9 m of visible gap: ideal 8.0 m/s² (exactly at the limit), but the lag leaves
        # 6.6 m and needs 10.9 m/s². This is the over-accept the lag modelling removes.
        self.assertAlmostEqual(required_decel_to_avoid(12.0, 9.0, 0.0), 144.0 / 13.2, places=3)
        self.assertGreater(required_decel_to_avoid(12.0, 9.0, 0.0), 8.0)


class LateralEscapeTests(unittest.TestCase):
    """可解性不能只由"能否刹住"定义：刹不住但能躲开，仍是可避免。"""

    def test_maneuver_time_is_acceleration_limited_below_the_speed_cap(self):
        # dy=1, a=3 -> t = 2*sqrt(1/3) = 1.155 s, peak lateral speed 1.73 m/s < 2.
        self.assertAlmostEqual(lateral_maneuver_time(1.0, 3.0, 2.0), 1.1547, places=3)

    def test_maneuver_time_respects_the_lateral_speed_cap(self):
        # dy=2 needs a peak of 2.45 m/s at 3 m/s^2, above the 2 m/s cap, so it cruises:
        # 2/2 + 2/3 = 1.667 s.
        self.assertAlmostEqual(lateral_maneuver_time(2.0, 3.0, 2.0), 1.667, places=3)

    def test_zero_shift_needs_no_time(self):
        self.assertEqual(lateral_maneuver_time(0.0, 3.0, 2.0), 0.0)

    def test_no_closing_means_steering_is_moot(self):
        escape = lateral_escape(10.0, 0.0)
        self.assertTrue(escape["feasible"])
        self.assertIsNone(escape["time_available_s"])

    def test_short_gap_leaves_no_time_to_steer(self):
        # 6 m at 14 m/s closing: 0.43 s available, 1.67 s needed.
        escape = lateral_escape(6.0, 14.0)
        self.assertFalse(escape["feasible"])

    def test_generous_gap_allows_the_steering_escape(self):
        escape = lateral_escape(40.0, 5.0)   # 8 s available
        self.assertTrue(escape["feasible"])

    def test_brake_only_and_steer_only_cases(self):
        brake_case = solvability(12.0, 8.0, 8.0)
        self.assertEqual(brake_case["solved_by"], "brake")
        none_case = solvability(14.0, 6.0, 14.0)
        self.assertEqual(none_case["solved_by"], "none")
        self.assertFalse(none_case["solvable"])

    def test_steering_alone_makes_a_brake_infeasible_case_solvable(self):
        # 16 m/s closing with 25 m of room: brake needs 256/(2*21.8)=5.9 (fine) - make it
        # infeasible by shrinking the gap, then check the steering branch can still save it.
        case = solvability(16.0, 20.0, 16.0)
        self.assertTrue(case["brake"]["feasible"] or case["steer"]["feasible"])
        tight = solvability(16.0, 12.0, 16.0)
        # 0.75 s available vs 1.67 s needed: neither branch works, so it is unavoidable.
        self.assertEqual(tight["solved_by"], "none")


class SteeringThresholdTests(unittest.TestCase):
    """横向分支何时才真正起作用：阈值以下它必然被制动分支支配。"""

    def test_default_threshold_is_high(self):
        threshold = steering_threshold_closing_speed()
        self.assertGreater(threshold, 20.0)
        self.assertLess(threshold, 30.0)

    def test_below_the_threshold_steering_never_rescues(self):
        # For every closing speed under the threshold, "steer-able" must imply "brake-able".
        limit = PHYSICAL_LIMITS
        threshold = steering_threshold_closing_speed()
        t_need = lateral_maneuver_time(limit["lateral_clearance_m"],
                                       limit["lat_accel_mps2"], limit["lat_speed_mps"])
        cases = 0
        for closing in (1.0, 3.0, 5.0, 8.0, 12.0, threshold * 0.95):
            gap = t_need * closing      # the tightest gap at which steering still works
            result = solvability(closing, gap, closing)
            if result["steer"]["feasible"]:
                cases += 1
                self.assertTrue(result["brake"]["feasible"],
                                msg=f"closing={closing} gap={gap}")
        self.assertGreater(cases, 0)

    def test_above_the_threshold_steering_can_be_the_only_way_out(self):
        threshold = steering_threshold_closing_speed()
        closing = threshold * 1.2
        t_need = lateral_maneuver_time(PHYSICAL_LIMITS["lateral_clearance_m"],
                                       PHYSICAL_LIMITS["lat_accel_mps2"],
                                       PHYSICAL_LIMITS["lat_speed_mps"])
        gap = t_need * closing
        result = solvability(closing, gap, closing)
        self.assertTrue(result["steer"]["feasible"])
        self.assertFalse(result["brake"]["feasible"])


class AdmissibleSolvabilityTests(unittest.TestCase):
    """主车因自身超速或跟车过近把自己开进不可避状态，应当判为高价值缺陷而非丢弃。"""

    def test_tailgating_ego_rescued_as_self_induced_unavoidable(self):
        # Ego at 7.5 m/s tailgating with only 1.5 m gap when a stationary hazard appears:
        # actual state needs > 8 m/s² (unavoidable), but at admissible headway (7.5 m) it needs
        # 56.25 / (2 * (7.5 - 1.5)) = 4.6875 <= 8.0 (solvable).
        # The headway duty only exists when the hazard is already in the ego's own lane.
        adm = admissible_solvability(7.5, 1.5, opponent_speed_mps=0.0,
                                     opponent_in_ego_lane=True)
        self.assertFalse(reference_solvable(7.5, 1.5, opponent_speed_mps=0.0)[0])
        self.assertTrue(adm["admissible_solvable"])
        self.assertTrue(adm["tailgating"])
        self.assertTrue(adm["self_induced_unavoidable"])
        defect = classify_defect(18.0, self_induced_unavoidable=True)
        self.assertEqual(defect["class"], "self_induced_unavoidable")

    def test_adjacent_lane_opponent_is_not_tailgating(self):
        # Side-by-side cut-in: the opponent sits a full lane away at the trigger instant.
        # 7 profiles were previously attributed to "tailgating" purely because the projected
        # clearance was small, though no same-lane headway duty existed.
        adm = admissible_solvability(7.355, 1.414, opponent_speed_mps=3.13,
                                     opponent_in_ego_lane=False)
        self.assertFalse(adm["tailgating"])
        self.assertFalse(adm["self_induced_unavoidable"])
        self.assertFalse(adm["speeding"])
        # Unknown lane membership must also refuse the attribution: proof is required.
        unknown = admissible_solvability(7.355, 1.414, opponent_speed_mps=3.13,
                                         opponent_in_ego_lane=None)
        self.assertFalse(unknown["tailgating"])
        self.assertFalse(unknown["self_induced_unavoidable"])

    def test_admissible_branch_uses_the_projected_closing_speed(self):
        # Same physical situation, two yardsticks: a scalar speed subtraction (7.5 m/s) versus
        # a projected closing speed (3.0 m/s). The counterfactual must follow the projected one,
        # otherwise actual and counterfactual demands are not comparable.
        scalar = admissible_solvability(7.5, 6.0, opponent_speed_mps=0.0,
                                        closing_override=None, opponent_in_ego_lane=True)
        projected = admissible_solvability(7.5, 6.0, opponent_speed_mps=0.0,
                                           closing_override=3.0, opponent_in_ego_lane=True)
        self.assertEqual(scalar["closing_source_admissible"], "speed_magnitude")
        self.assertEqual(projected["closing_source_admissible"], "projected_trajectory")
        self.assertLess(projected["admissible_required_decel_mps2"],
                        scalar["admissible_required_decel_mps2"])

    def test_adjacent_lane_does_not_inflate_the_admissible_gap(self):
        # Previously g_adm was raised to v_adm*t_min before lane_ok was known, handing a
        # same-lane following cushion to a counterfactual that never owed one.
        # 7.5 m/s on a 17.88 m/s road: not speeding, opponent beside the ego.
        adm = admissible_solvability(7.5, 3.0, opponent_speed_mps=0.0,
                                     opponent_in_ego_lane=False)
        self.assertEqual(adm["admissible_gap_m"], 3.0)
        # Same call in-lane: the counterfactual is allowed to use the 1.0 s headway.
        in_lane = admissible_solvability(7.5, 3.0, opponent_speed_mps=0.0,
                                         opponent_in_ego_lane=True)
        self.assertEqual(in_lane["admissible_gap_m"], 7.5)

    def test_pure_speeding_triggers_self_induced_with_projected_closing(self):
        # actual: closing 20 m/s, gap 25 m -> a_req = 400/(2*(25-4)) = 9.52 > 8 (unavoidable)
        # admissible at v_adm=17.88: closing 20-2.12 = 17.88, g_adm=25
        #   -> a_req = 319.7/(2*(25-3.58)) = 7.46 <= 8 (solvable)
        # Before the speed-cut fix both branches produced a_req = 9.52, so this never fired.
        adm = admissible_solvability(20.0, 25.0, opponent_speed_mps=0.0,
                                     closing_override=20.0, opponent_in_ego_lane=True,
                                     speed_limit_mps=17.8816)
        self.assertTrue(adm["speeding"])
        self.assertFalse(adm["tailgating"])
        self.assertAlmostEqual(adm["admissible_closing_speed_mps"], 17.8816, places=3)
        self.assertTrue(adm["admissible_solvable"])
        self.assertTrue(adm["self_induced_unavoidable"])

    def test_road_speed_limit_overrides_the_hardcoded_admissible_limit(self):
        # Speeding must be judged against the road limit carried by the case, not a constant.
        # 7.8 m/s exceeds a 7.5 m/s limit by more than the 0.2 m/s tolerance,
        # yet sits comfortably under a 13.9 m/s limit. Both limits passed explicitly so the
        # assertion does not depend on the map-derived default.
        at_75 = admissible_solvability(7.8, 20.0, opponent_speed_mps=0.0,
                                       opponent_in_ego_lane=True, speed_limit_mps=7.5)
        wider_road = admissible_solvability(7.8, 20.0, opponent_speed_mps=0.0,
                                            opponent_in_ego_lane=True, speed_limit_mps=13.9)
        self.assertTrue(at_75["speeding"])
        self.assertFalse(wider_road["speeding"])
        self.assertEqual(wider_road["admissible_speed_limit_mps"], 13.9)

    def test_evaluate_result_marks_tailgating_collision_as_valuable(self):
        trace = []
        for i in range(40):
            trace.append({
                "time_s": round(i * 0.05, 4),
                "ego_speed_mps": 7.5,
                "npc_speed_mps": 0.0,
                "clearance_proxy_m": 1.5,
                "npc_longitudinal_m": max(0.1, 10.0 - i * 0.375),
                "npc_lateral_m": 0.0,
                "npc_accel_world": {"x": 0.0, "y": 0.0},
                "npc_yaw_deg": 0.0,
                "event_triggered": i >= 10,
            })
        result = {
            "trace": trace,
            "collision_events": [{"other_role_id": "npc"}],
            "ego_collision": True,
            "collision_time_s": 1.95,
        }
        verdict = evaluate_result(result, {"recipe": {"family": "cut_in"}, "dt": 0.05})
        self.assertEqual(verdict["verdict"], "valuable")
        self.assertTrue(verdict["self_induced_unavoidable"])
        self.assertEqual(verdict["criterion_version"], CRITERION_VERSION)


class SearchGuidanceIsolationTests(unittest.TestCase):
    """搜索引导量必须与价值判定物理隔离：引导量只排序候选，绝不改变 verdict。"""

    def test_guidance_orders_near_misses_continuously(self):
        far = search_guidance({"trace": [{"clearance_proxy_m": 12.0}, {"clearance_proxy_m": 8.0}]})
        near = search_guidance({"trace": [{"clearance_proxy_m": 12.0}, {"clearance_proxy_m": 0.4}]})
        overlap = search_guidance({"trace": [{"clearance_proxy_m": -0.2}]})
        self.assertTrue(far["guidance_only"])
        self.assertLess(far["danger_score"], near["danger_score"])
        self.assertLess(near["danger_score"], overlap["danger_score"])

    def test_verdict_is_invariant_to_post_onset_clearance_guidance(self):
        # Two non-colliding runs with identical onset state but completely different post-onset
        # minimum clearance (one near-miss 0.1 m, one wide 9.0 m) must receive the exact same
        # verdict from evaluate_result, while search_guidance distinguishes them.
        def make_run(min_post_clr):
            rows = []
            for i in range(30):
                clr = 10.0 if i <= 5 else min_post_clr
                rows.append({
                    "time_s": round(i * 0.05, 4),
                    "ego_speed_mps": 7.0,
                    "npc_speed_mps": 2.0,
                    "clearance_proxy_m": clr,
                    "npc_longitudinal_m": 12.0 - i * 0.25,
                    "npc_accel_world": {"x": 0.0, "y": 0.0},
                    "npc_yaw_deg": 0.0,
                    "event_triggered": i >= 5,
                })
            return {"trace": rows, "collision_events": [], "ego_collision": False}

        run_near = make_run(0.1)
        run_far = make_run(9.0)
        v_near = evaluate_result(run_near, {"dt": 0.05})
        v_far = evaluate_result(run_far, {"dt": 0.05})
        self.assertEqual(v_near["verdict"], v_far["verdict"])
        self.assertEqual(v_near["required_decel_mps2"], v_far["required_decel_mps2"])
        self.assertGreater(search_guidance(run_near)["danger_score"],
                           search_guidance(run_far)["danger_score"])

