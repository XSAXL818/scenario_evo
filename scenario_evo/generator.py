"""场景生成器：给定主车策略与场景族，自动搜出"合格策略可解、当前主车失败"的场景。

架构升级（吸收四专家评审意见）：
1. 直接复用 `SuiteRuntime.run()`（去除早先借道 `periodic_campaign.run_online()` 的冗余层），
   在一次搜索会话中复用同一个 CARLA 连接与 Runtime 实例；
2. 搜索轴参数化（`axis`）：支持 `trigger_at_s` 或 `recipe.parameters` 中的任意连续参数
   （如 `npc_speed`、`trigger_distance`、`walk_speed`）；
3. 连续引导与价值判定物理隔离：当粗扫未直接撞上时，利用 `value.search_guidance(result)` 的
   `danger_score` 定位最危险波谷并加密采样（吸收 C2CFuzz 中间冲突引导思想），
   但引导量绝不进入 `verdict`；
4. 内建三种等仿真预算搜索策略（`--strategy guided|grid|random`），并输出逐次仿真的
   **发现曲线（Discovery Curve：累计 valuable 数与累计互异缺陷签名数）**。
"""
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from .interaction import interaction_hash          # noqa: E402
from .pipeline import write_json                   # noqa: E402
from .report import signature as make_signature    # noqa: E402
from .suite_domain import ALL_FAMILIES, validate_case  # noqa: E402
from .suite_export import export_case              # noqa: E402
from .value import CRITERION_VERSION, classify_defect, evaluate_result, search_guidance  # noqa: E402

AXIS = "trigger_at_s"
TOP_LEVEL_AXES = {"trigger_at_s", "warmup_s", "post_entry_brake",
                  "side_spawn_distance", "side_merge_delay", "side_merge_gap"}


class Generator:
    """Search loop over a hazard axis, supporting guided, grid, and random strategies."""

    def __init__(self, template, policy_behavior="normal", policy_perception="ground_truth",
                 warmup_s=4.0, target_speed_mps=7.0, axis=AXIS, out_dir=None, verbose=True,
                 runtime=None, sut_name="BehaviorAgent", sut_kwargs=None):
        if isinstance(template, dict):
            self.template = json.loads(json.dumps(template))
        else:
            self.template = json.loads(Path(template).read_text(encoding="utf-8"))
        self.policy_behavior = policy_behavior
        self.policy_perception = policy_perception
        self.warmup_s = warmup_s
        self.target_speed_mps = target_speed_mps
        self.axis = axis
        self.out_dir = Path(out_dir or (ROOT / "outputs" / "generated"))
        self.verbose = verbose
        self.runs = []
        self._runtime = runtime
        # SUT 抽象层（P2-M1）：默认值与 v1 完全一致
        self.sut_name = sut_name
        self.sut_kwargs = dict(sut_kwargs or {})
        self._template_policy = (self.template or {}).get("policy")

    def _get_runtime(self):
        if self._runtime is None:
            from .suite_runtime import SuiteRuntime
            self._runtime = SuiteRuntime()
        return self._runtime

    def _sut_spec(self):
        """按当前 SUT 配置生成溯源字典（默认等价于历史 policy_spec）。"""
        from .sut import make_sut
        kwargs = dict(self.sut_kwargs)
        kwargs.setdefault("behavior", self.policy_behavior)
        if self.sut_name != "CallableSUT":
            kwargs.setdefault("perception", self.policy_perception)
        return make_sut(self.sut_name, **kwargs).spec()

    # --- case construction -------------------------------------------------
    def build(self, value, axis=None):
        target_axis = axis or self.axis
        val = round(float(value), 3)
        case = json.loads(json.dumps(self.template))
        case["warmup_s"] = self.warmup_s
        case["warmup_target_speed_mps"] = self.target_speed_mps
        family = (case.get("recipe") or {}).get("family")
        params = (case.get("recipe") or {}).get("parameters") or {}

        if target_axis in TOP_LEVEL_AXES:
            case[target_axis] = val
            if target_axis == "side_spawn_distance":
                route = case.get("route") or []
                idx = max(0, min(len(route) - 1, round(val)))
                if route:
                    pt = route[idx]
                    yaw_rad = math.radians(pt.get("yaw", 0.0))
                    rx, ry = -math.sin(yaw_rad), math.cos(yaw_rad)
                    for act in case.get("actors") or []:
                        if act.get("id") in ("side", "merging"):
                            old_sp = act.get("spawn") or {}
                            dx = old_sp.get("x", pt["x"]) - route[0]["x"]
                            dy = old_sp.get("y", pt["y"]) - route[0]["y"]
                            lat_sign = 1.0 if (dx * rx + dy * ry) >= 0 else -1.0
                            lane_w = 3.5
                            act["spawn"] = {
                                "x": pt["x"] + lat_sign * lane_w * rx,
                                "y": pt["y"] + lat_sign * lane_w * ry,
                                "z": pt.get("z", 0.0) + 0.5,
                                "yaw": pt.get("yaw", 0.0),
                            }
            elif target_axis == "side_merge_delay":
                for ev in case.get("events") or []:
                    if (ev.get("action") or {}).get("type") == "merge":
                        ev["trigger"]["delay_s"] = val
            elif target_axis == "side_merge_gap":
                for ev in case.get("events") or []:
                    if (ev.get("action") or {}).get("type") == "merge":
                        ev["trigger"]["max_gap_m"] = val
        elif target_axis in params:
            # Clamp to the domain bounds of this family so sampling never crashes validate_recipe.
            bounds = (ALL_FAMILIES.get(family) or {}).get(target_axis)
            if bounds:
                val = round(max(bounds[0], min(bounds[1], val)), 3)
            case["recipe"]["parameters"][target_axis] = val
            # Synchronize compiled v2 events that depend on recipe parameters:
            if family == "cutout_reveal" and target_axis == "evade_trigger_gap":
                for ev in case.get("events") or []:
                    if ev.get("id") == "occluder_evades":
                        ev["trigger"]["max_gap_m"] = val
            elif family == "cutout_reveal" and target_axis == "occluder_speed":
                for act in case.get("actors") or []:
                    if act.get("id") == "occluder":
                        act["cruise_speed_mps"] = val
            elif family == "cutout_reveal" and target_axis == "occluder_distance":
                route = case.get("route") or []
                idx = max(0, min(len(route) - 1, round(val)))
                if route:
                    pose = json.loads(json.dumps(route[idx]))
                    pose["z"] = pose.get("z", 0.0) + 0.5
                    for act in case.get("actors") or []:
                        if act.get("id") == "occluder":
                            act["spawn"] = pose
            elif family == "cutout_reveal" and target_axis == "obstacle_distance":
                route = case.get("route") or []
                idx = max(0, min(len(route) - 1, round(val)))
                if route:
                    pose = json.loads(json.dumps(route[idx]))
                    pose["z"] = pose.get("z", 0.0) + 0.5
                    for act in case.get("actors") or []:
                        if act.get("id") == "obstacle":
                            act["spawn"] = pose
            elif family == "brake_then_merge" and target_axis == "merge_trigger_distance":
                for ev in case.get("events") or []:
                    if ev.get("id") == "merge_on_response":
                        ev["trigger"]["max_gap_m"] = val
            elif family == "brake_then_merge" and target_axis == "merge_delay":
                for ev in case.get("events") or []:
                    if ev.get("id") == "merge_on_response":
                        ev["trigger"]["delay_s"] = val
            elif family == "brake_then_merge" and target_axis == "merge_speed":
                for act in case.get("actors") or []:
                    if act.get("id") == "merging":
                        act["cruise_speed_mps"] = val
            elif family == "brake_then_merge" and target_axis == "merge_distance":
                route = case.get("route") or []
                idx = max(0, min(len(route) - 1, round(val)))
                if route:
                    pt = route[idx]
                    yaw_rad = math.radians(pt.get("yaw", 0.0))
                    rx, ry = -math.sin(yaw_rad), math.cos(yaw_rad)
                    for act in case.get("actors") or []:
                        if act.get("id") == "merging":
                            old_sp = act.get("spawn") or {}
                            dx = old_sp.get("x", pt["x"]) - route[0]["x"]
                            dy = old_sp.get("y", pt["y"]) - route[0]["y"]
                            lat_sign = 1.0 if (dx * rx + dy * ry) >= 0 else -1.0
                            lane_w = 3.5
                            act["spawn"] = {
                                "x": pt["x"] + lat_sign * lane_w * rx,
                                "y": pt["y"] + lat_sign * lane_w * ry,
                                "z": pt.get("z", 0.0) + 0.5,
                                "yaw": pt.get("yaw", 0.0),
                            }
            elif family in ("cutin_online", "queue_occupy") and target_axis == "side_speed":
                for act in case.get("actors") or []:
                    if act.get("id") == "side":
                        act["cruise_speed_mps"] = val
            elif family == "queue_occupy" and target_axis == "queue_delay":
                for ev in case.get("events") or []:
                    if ev.get("id") == "tail_brakes":
                        ev["trigger"]["delay_s"] = val
            elif family == "queue_occupy" and target_axis == "tail_distance":
                route = case.get("route") or []
                idx = max(0, min(len(route) - 1, round(val)))
                if route:
                    pose = json.loads(json.dumps(route[idx]))
                    pose["z"] = pose.get("z", 0.0) + 0.5
                    for act in case.get("actors") or []:
                        if act.get("id") == "tail":
                            act["spawn"] = pose
        else:
            case[target_axis] = val

        tag = "t" if target_axis == "trigger_at_s" else target_axis[:4]
        perc_tag = "_los" if self.policy_perception == "los_occluded" else ""
        case["id"] = f"gen_{self.policy_behavior}{perc_tag}_{tag}{val:g}"
        case["policy"] = self._sut_spec()
        case.pop("content_hash", None)
        case["content_hash"] = interaction_hash(case)
        validate_case(case)
        return case

    def build_multi(self, point_dict):
        """Construct a validated case updating multiple axes simultaneously (e.g. 2D search)."""
        case = None
        parts = []
        for idx, (ax, raw_v) in enumerate(point_dict.items()):
            v = round(float(raw_v), 3)
            if idx == 0:
                case = self.build(v, axis=ax)
            else:
                old_tpl = self.template
                try:
                    self.template = case
                    case = self.build(v, axis=ax)
                finally:
                    self.template = old_tpl
            tag = "t" if ax == "trigger_at_s" else ax[:4]
            parts.append(f"{tag}{v:g}")
        perc_tag = "_los" if self.policy_perception == "los_occluded" else ""
        case["id"] = f"gen_{self.policy_behavior}{perc_tag}_" + "_".join(parts)
        case["policy"] = self._sut_spec()
        case.pop("content_hash", None)
        case["content_hash"] = interaction_hash(case)
        validate_case(case)
        return case

    def run_point(self, point_dict):
        """Run CARLA evaluation on a multi-axis point dictionary {axis_x: x, axis_y: y}."""
        axes = list(point_dict.keys())
        x_val = round(float(point_dict[axes[0]]), 3)
        y_val = round(float(point_dict[axes[1]]), 3) if len(axes) > 1 else None
        try:
            case = self.build_multi(point_dict)
        except Exception:
            rec = {
                "point": dict(point_dict), "x": x_val, "y": y_val,
                "ok": False, "verdict": "no_result", "collision": False,
                "error": sys.exc_info()[1].__class__.__name__,
            }
            self.runs.append(rec)
            return rec
        run_dir = self.out_dir / "runs" / case["id"] / "cases" / "online_case"
        res_path = run_dir / "result.json"
        case_path = run_dir / "scenario.json"
        if not res_path.is_file():
            run_dir.mkdir(parents=True, exist_ok=True)
            case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                runtime = self._get_runtime()
                raw_res = runtime.run(case)
                raw_res["phase"] = "search_in_process_2d"
                raw_res["value_evaluation"] = evaluate_result(raw_res, case)
                res_path.write_text(json.dumps(raw_res, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                rec = {
                    "point": dict(point_dict), "x": x_val, "y": y_val,
                    "ok": False, "verdict": "no_result", "collision": False,
                    "error": sys.exc_info()[1].__class__.__name__,
                }
                self.runs.append(rec)
                return rec
        data = json.loads(res_path.read_text(encoding="utf-8"))
        val = evaluate_result(data, case)
        defect = classify_defect(
            val.get("required_decel_mps2"),
            self_induced_unavoidable=bool(val.get("self_induced_unavoidable")),
        )
        guidance = search_guidance(data)
        family = (case.get("recipe") or {}).get("family") or "unknown"
        blueprint = case.get("npc_blueprint") or ""
        opponent = blueprint.split(".")[1] if "." in blueprint else (blueprint or "tesla")
        sig = (
            list(make_signature({
                "family": family,
                "opponent": opponent,
                "defect_class": defect["class"],
                "required": val.get("required_decel_mps2"),
                "gap": val.get("gap_m"),
            }))
            if val.get("verdict") == "valuable" else None
        )
        rec = {
            "point": {axes[0]: x_val, axes[1]: y_val} if y_val is not None else {axes[0]: x_val},
            "x": x_val, "y": y_val,
            "case_id": case["id"],
            "ok": True,
            "collision": bool(data.get("ego_collision") or data.get("collision")),
            "verdict": val.get("verdict"),
            "gap_m": val.get("gap_m"),
            "closing_speed_mps": val.get("closing_speed_mps"),
            "required_decel_mps2": val.get("required_decel_mps2"),
            "solved_by": val.get("solved_by"),
            "self_induced_unavoidable": bool(val.get("self_induced_unavoidable")),
            "defect_class": defect["class"] if val.get("verdict") == "valuable" else None,
            "signature": sig,
            "guidance": guidance,
        }
        self.runs.append(rec)
        return rec

    def search_2d(self, lo_x, hi_x, steps_x, axis_y, lo_y, hi_y, steps_y, budget=None):
        """2D coupled adaptive boundary search over (self.axis, axis_y)."""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.runs = []
        xs = self.plan(lo_x, hi_x, steps_x)
        ys = self.plan(lo_y, hi_y, steps_y)
        grid = {}
        for ix, x in enumerate(xs):
            for iy, y in enumerate(ys):
                if budget is not None and len(self.runs) >= budget:
                    break
                grid[(ix, iy)] = self.run_point({self.axis: x, axis_y: y})

        # Adaptive boundary midpoint refinement between adjacent grid cells with different collision outcomes
        candidates = []
        visited = {(round(r["x"], 3), round(r["y"], 3)) for r in self.runs if r.get("x") is not None}
        for (ix, iy), r1 in list(grid.items()):
            for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
                r2 = grid.get((ix + dx, iy + dy))
                if not r2 or not r1.get("ok") or not r2.get("ok"):
                    continue
                if bool(r1.get("collision")) != bool(r2.get("collision")):
                    mx = round(0.5 * (float(r1["x"]) + float(r2["x"])), 3)
                    my = round(0.5 * (float(r1["y"]) + float(r2["y"])), 3)
                    if (mx, my) not in visited:
                        visited.add((mx, my))
                        score = max(
                            float((r1.get("guidance") or {}).get("danger_score", 0.0)),
                            float((r2.get("guidance") or {}).get("danger_score", 0.0)),
                        )
                        candidates.append((score, mx, my))
        candidates.sort(key=lambda item: -item[0])
        for _, mx, my in candidates:
            if budget is not None and len(self.runs) >= budget:
                break
            self.run_point({self.axis: mx, axis_y: my})

        errors = [r for r in self.runs if not r.get("ok")]
        defect_classes = Counter(
            r.get("defect_class") or "valuable"
            for r in self.runs if r.get("verdict") == "valuable"
        )
        verdicts = Counter(r.get("verdict") or "unknown" for r in self.runs)
        family = (self.template.get("recipe") or {}).get("family") or "cut_in"
        summary = {
            "schema": "scenario-search-2d-v1",
            "criterion_version": CRITERION_VERSION,
            "family": family,
            "policy_behavior": self.policy_behavior,
            "policy_perception": self.policy_perception,
            "axis_x": self.axis,
            "axis_y": axis_y,
            "coarse_grid": [len(xs), len(ys)],
            "total_evaluations": len(self.runs),
            "conclusive": not errors,
            "collisions": sum(1 for r in self.runs if r.get("collision")),
            "valuable_count": sum(1 for r in self.runs if r.get("verdict") == "valuable"),
            "verdicts": dict(verdicts),
            "defect_classes": dict(defect_classes),
            "discovery_curve": self._discovery_curve(),
            "runs": self.runs,
        }
        (self.out_dir / "search_2d.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return summary

    # --- one evaluation ----------------------------------------------------
    def run(self, value):
        val = round(float(value), 3)
        try:
            case = self.build(val)
        except Exception:
            record = {
                self.axis: val, "trigger_at_s": val, "axis": self.axis, "axis_value": val,
                "ok": False, "verdict": "no_result", "collision": False,
                "error": sys.exc_info()[1].__class__.__name__,
            }
            self.runs.append(record)
            return record

        case_path = self.out_dir / "cases" / f"{case['id']}.json"
        case_path.parent.mkdir(parents=True, exist_ok=True)
        case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")

        run_folder = self.out_dir / "runs" / case["id"] / "cases" / "online_case"
        if run_folder.exists():
            import shutil
            shutil.rmtree(run_folder)

        try:
            runtime = self._get_runtime()
            data = runtime.run(case)
            data["content_hash"] = case["content_hash"]
            data["recipe"] = case.get("recipe")
            export_case(case, run_folder)
            write_json(run_folder / "result.json", data)
        except Exception:
            record = {
                self.axis: val, "trigger_at_s": val, "axis": self.axis, "axis_value": val,
                "ok": False, "verdict": "no_result", "collision": False,
                "error": sys.exc_info()[1].__class__.__name__,
            }
            self.runs.append(record)
            return record

        result_file = run_folder / "result.json"
        record = {self.axis: val, "trigger_at_s": val, "axis": self.axis, "axis_value": val, "ok": True}
        if not result_file.is_file():
            record.update({"ok": False, "verdict": "no_result", "collision": False,
                           "error": "missing_result_json"})
            self.runs.append(record)
            return record

        value_verdict = evaluate_result(data, case)
        guidance = search_guidance(data)
        defect_info = classify_defect(
            value_verdict.get("required_decel_mps2"),
            self_induced_unavoidable=bool(value_verdict.get("self_induced_unavoidable")),
        )
        blueprint = case.get("npc_blueprint") or ""
        opponent = blueprint.split(".")[1] if "." in blueprint else (blueprint or "tesla")
        sig = make_signature({
            "family": (case.get("recipe") or {}).get("family"),
            "opponent": opponent,
            "defect_class": defect_info["class"],
            "required": value_verdict.get("required_decel_mps2"),
            "gap": value_verdict.get("gap_m"),
        })

        record.update({
            "case_id": case["id"],
            "content_hash": case["content_hash"],
            "verdict": value_verdict.get("verdict"),
            "self_induced_unavoidable": bool(value_verdict.get("self_induced_unavoidable")),
            "defect_class": defect_info["class"] if value_verdict.get("verdict") == "valuable" else None,
            "signature": list(sig) if value_verdict.get("verdict") == "valuable" else None,
            "collision": bool(data.get("collision_events")),
            "reason": value_verdict.get("failure_reasons"),
            "gap_m": value_verdict.get("gap_m"),
            "ego_speed_mps": value_verdict.get("ego_speed_mps"),
            "opponent_speed_mps": value_verdict.get("opponent_speed_mps"),
            "closing_speed_mps": value_verdict.get("closing_speed_mps"),
            "required_decel_mps2": value_verdict.get("required_decel_mps2"),
            "a_lat": (value_verdict.get("motion") or {}).get("max_lateral_accel_mps2"),
            "a_lat_source": (value_verdict.get("motion") or {}).get("source"),
            "guidance": guidance,
        })
        self.runs.append(record)
        if self.verbose:
            print(f"  {self.axis}={val:5.2f}  {str(record['verdict']):22s} "
                  f"collision={record['collision']} gap={record['gap_m']} "
                  f"req={record['required_decel_mps2']} "
                  f"min_clr={guidance.get('min_clearance_m')}", flush=True)
        return record

    # --- coarse scan -------------------------------------------------------
    def plan(self, lo, hi, steps):
        step = (hi - lo) / max(1, steps - 1)
        return [round(lo + index * step, 3) for index in range(steps)]

    def scan(self, lo, hi, steps):
        records = [self.run(value) for value in self.plan(lo, hi, steps)]
        colliding = [record.get("axis_value", record.get("trigger_at_s"))
                     for record in records if record.get("collision")]
        if self.verbose:
            print(f"碰撞出现 {len(colliding)}/{len(records)} 次：{colliding}", flush=True)
        return records

    # --- refine the band edges --------------------------------------------
    def refine_edge(self, failing, passing, tolerance=0.05, max_iter=8, budget_limit=None):
        """Bisect between a failing and a passing point to the band edge."""
        for _ in range(max_iter):
            if budget_limit is not None and len(self.runs) >= budget_limit:
                break
            if abs(failing - passing) <= tolerance:
                break
            middle = round((failing + passing) / 2, 3)
            record = self.run(middle)
            if record.get("collision"):
                failing = middle
            else:
                passing = middle
        return failing, passing

    def _discovery_curve(self):
        """Cumulative valuable count and distinct signature count at each simulation step."""
        curve = []
        val_count = 0
        sigs = set()
        for idx, rec in enumerate(self.runs, start=1):
            if rec.get("verdict") == "valuable":
                val_count += 1
                sig = tuple(rec.get("signature") or (rec.get("defect_class") or "valuable",))
                sigs.add(sig)
            curve.append({
                "step": idx,
                "axis_value": rec.get("axis_value", rec.get("trigger_at_s")),
                "verdict": rec.get("verdict"),
                "cumulative_valuable": val_count,
                "cumulative_signatures": len(sigs),
            })
        return curve

    # --- the whole pipeline ------------------------------------------------
    def search(self, lo, hi, steps, strategy="guided", budget=None, seed=42):
        total_budget = int(budget) if budget is not None else None
        if strategy == "grid":
            n_points = total_budget if total_budget is not None else steps
            records = self.scan(lo, hi, n_points)
            bands = []
        elif strategy == "random":
            n_points = total_budget if total_budget is not None else steps
            rng = random.Random(seed)
            points = [round(rng.uniform(lo, hi), 3) for _ in range(n_points)]
            records = [self.run(val) for val in points]
            bands = []
        else:
            coarse_steps = min(steps, total_budget) if total_budget is not None else steps
            records = self.scan(lo, hi, coarse_steps)

            # Guidance-assisted bracket probing when coarse scan missed the narrow collision band:
            colliding = sorted(
                record.get("axis_value", record.get("trigger_at_s"))
                for record in records if record.get("collision")
            )
            if not colliding and len(records) >= 2:
                if total_budget is None or len(self.runs) < total_budget:
                    ranked = sorted(
                        records,
                        key=lambda r: float((r.get("guidance") or {}).get("danger_score") or 0.0),
                        reverse=True,
                    )
                    best = ranked[0]
                    best_x = best.get("axis_value", best.get("trigger_at_s"))
                    if isinstance(best_x, (int, float)) and ((best.get("guidance") or {}).get("danger_score") or 0.0) > 0:
                        step = (hi - lo) / max(1, coarse_steps - 1)
                        probes = [round(max(lo, min(hi, best_x - 0.5 * step)), 3),
                                  round(max(lo, min(hi, best_x + 0.5 * step)), 3)]
                        for p in probes:
                            if total_budget is not None and len(self.runs) >= total_budget:
                                break
                            if all(abs(p - (r.get("axis_value", r.get("trigger_at_s")) or 0)) > 1e-3 for r in records):
                                rec = self.run(p)
                                records.append(rec)
                        colliding = sorted(
                            record.get("axis_value", record.get("trigger_at_s"))
                            for record in records if record.get("collision")
                        )

            bands = []
            if colliding:
                groups, current = [], [colliding[0]]
                step = (hi - lo) / max(1, coarse_steps - 1)
                for value in colliding[1:]:
                    if value - current[-1] <= step * 1.5:
                        current.append(value)
                    else:
                        groups.append(current)
                        current = [value]
                groups.append(current)
                for group in groups:
                    low = group[0] - step
                    high = group[-1] + step
                    inside = [
                        value for value in records
                        if low <= value.get("axis_value", value.get("trigger_at_s")) <= high
                        and value.get("collision")
                    ]
                    outside_low = sorted(
                        [value for value in records
                         if value.get("axis_value", value.get("trigger_at_s")) < group[0]
                         and not value.get("collision")],
                        key=lambda r: r.get("axis_value", r.get("trigger_at_s")),
                    )
                    outside_high = sorted(
                        [value for value in records
                         if value.get("axis_value", value.get("trigger_at_s")) > group[-1]
                         and not value.get("collision")],
                        key=lambda r: r.get("axis_value", r.get("trigger_at_s")),
                    )
                    left = (self.refine_edge(group[0], outside_low[-1].get("axis_value", outside_low[-1].get("trigger_at_s")),
                                             budget_limit=total_budget)
                            if outside_low else (None, group[0]))
                    right = (self.refine_edge(group[-1], outside_high[0].get("axis_value", outside_high[0].get("trigger_at_s")),
                                              budget_limit=total_budget)
                             if outside_high else (group[-1], None))
                    bands.append({
                        "axis": self.axis,
                        "left_fail": left[0], "left_pass": left[1],
                        "right_fail": right[0], "right_pass": right[1],
                        "samples": [value.get("axis_value", value.get("trigger_at_s")) for value in inside],
                    })

        errors = [record for record in self.runs if record.get("ok") is False]
        defect_modes = Counter(
            rec.get("defect_class") or "valuable"
            for rec in self.runs if rec.get("verdict") == "valuable"
        )
        distinct_sigs = {
            tuple(rec.get("signature") or (rec.get("defect_class") or "valuable",))
            for rec in self.runs if rec.get("verdict") == "valuable"
        }
        curve = self._discovery_curve()
        first_valuable_step = next((pt["step"] for pt in curve if pt["cumulative_valuable"] >= 1), None)

        summary = {
            "schema": "generator-search-v1",
            "criterion_version": CRITERION_VERSION,
            "policy_behavior": self.policy_behavior,
            "policy_perception": self.policy_perception,
            "axis": self.axis,
            "strategy": strategy,
            "guidance_only": True,
            "scanned": len(records),
            "total_evaluations": len(self.runs),
            "errors": len(errors),
            "error_kinds": sorted({record.get("error") for record in errors if record.get("error")}),
            "conclusive": not errors,
            "collisions": sum(1 for record in self.runs if record.get("collision")),
            "valuable": sum(1 for record in self.runs if record.get("verdict") == "valuable"),
            "distinct_signatures": len(distinct_sigs),
            "defect_modes": dict(defect_modes),
            "first_valuable_step": first_valuable_step,
            "bands": bands,
            "discovery_curve": curve,
            "runs": self.runs,
        }
        if errors:
            print(f"警告：{len(errors)}/{len(self.runs)} 次运行未能完成"
                  f"（{summary['error_kinds']}），本次搜索结论无效", flush=True)
        target = self.out_dir / "search.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary


def main(argv=None):
    argv = argv or sys.argv[1:]
    template = argv[0] if argv else str(ROOT / "outputs/cutin_batch/cases/case_000001/scenario.json")
    behavior = argv[1] if len(argv) > 1 else "normal"
    generator = Generator(template, policy_behavior=behavior,
                          out_dir=ROOT / "outputs" / f"generated_{behavior}")
    summary = generator.search(lo=2.0, hi=10.0, steps=9)
    print(f"\n{summary['policy_behavior']}: 扫描 {summary['scanned']} 次，"
          f"总评估 {summary['total_evaluations']} 次，"
          f"碰撞 {summary['collisions']}，valuable {summary['valuable']}")
    for band in summary["bands"]:
        print(f"  失败区间: 左边界 {band['left_fail']} (失败) / {band['left_pass']} (通过)；"
              f"右边界 {band['right_fail']} (失败) / {band['right_pass']} (通过)")
    return 0


def _compile_family_template(runtime, family, seed=42):
    """Compile a fresh base case for `family` from the first route in `runtime.discover()`."""
    from .suite_domain import deterministic_recipes
    routes = runtime.discover()
    recipes = deterministic_recipes(4, seed, [family])
    if family == "cutout_reveal":
        for rec in recipes:
            # Keep the lead occluder close enough (9.5 m) to follow the ego's acceleration
            # before swerving out to expose the stationary obstacle.
            rec["parameters"]["occluder_distance"] = 9.5
            rec["parameters"]["obstacle_distance"] = max(36.0, rec["parameters"]["obstacle_distance"])
            rec["parameters"]["occluder_speed"] = 7.5
    elif family == "brake_then_merge":
        for rec in recipes:
            # Calibrate lead_distance=44, trigger_distance=31, lead_speed=5.2 so lead_brakes
            # fires at t~3.5 s while the lead is still ~30 m ahead of the ego, leaving a
            # 15-25 m gap for the adjacent merging car (at merge_distance=16) to cut in.
            rec["parameters"]["lead_distance"] = 44.0
            rec["parameters"]["trigger_distance"] = 31.0
            rec["parameters"]["lead_speed"] = 5.2
            rec["parameters"]["brake"] = 0.7
            rec["parameters"]["merge_distance"] = 16.0
            rec["parameters"]["merge_speed"] = 6.0
            rec["parameters"]["merge_delay"] = 0.2
            rec["parameters"]["ego_brake_threshold"] = 0.05
    elif family == "cutin_online":
        for rec in recipes:
            rec["parameters"]["lead_distance"] = 85.0
            rec["parameters"]["lead_trigger"] = 96.0
            rec["parameters"]["side_distance"] = 50.0
            rec["parameters"]["side_trigger"] = 62.0
            rec["parameters"]["lead_speed"] = 7.5
            rec["parameters"]["side_speed"] = 6.0
            rec["parameters"]["lead_brake"] = 0.7
            rec["parameters"]["side_brake"] = 0.7
            rec["parameters"]["ego_brake_threshold"] = 0.05
    elif family == "queue_occupy":
        for rec in recipes:
            rec["parameters"]["head_distance"] = 40.0
            rec["parameters"]["tail_distance"] = 22.0
            rec["parameters"]["side_distance"] = 48.0
            rec["parameters"]["head_trigger"] = 48.0
            rec["parameters"]["tail_trigger"] = 34.0
            rec["parameters"]["side_trigger"] = 60.0
            rec["parameters"]["head_speed"] = 6.5
            rec["parameters"]["tail_speed"] = 7.0
            rec["parameters"]["side_speed"] = 6.0
            rec["parameters"]["head_brake"] = 0.7
            rec["parameters"]["tail_brake"] = 0.7
            rec["parameters"]["side_brake"] = 0.7
            rec["parameters"]["queue_delay"] = 0.2
            rec["parameters"]["ego_brake_threshold"] = 0.05
    last_err = None
    for idx, route in enumerate(routes):
        recipe = recipes[idx % len(recipes)]
        try:
            case = runtime.compile(recipe, route, f"tpl_{family}", seed + idx)
            if family in ("brake_then_merge", "cutin_online", "queue_occupy"):
                # Keep merging actor at the ego's cruise speed without being throttled by
                # the distant stopped lead/queue cars ahead.
                case["npc_safety"]["min_gap_m"] = 2.0
                case["npc_safety"]["reaction_time_s"] = 0.2
                case["npc_safety"]["assumed_deceleration_mps2"] = 6.0
            if family == "cutin_online":
                # Convert the side actor's prefix brake event into a reactive lateral merge
                # behind the distant lead blocker, positioning side at 18 m ahead of ego.
                pt = route[18]
                yaw_rad = math.radians(pt.get("yaw", 0.0))
                rx, ry = -math.sin(yaw_rad), math.cos(yaw_rad)
                for act in case.get("actors") or []:
                    if act.get("id") == "side":
                        old_sp = act.get("spawn") or {}
                        dx = old_sp.get("x", pt["x"]) - route[0]["x"]
                        dy = old_sp.get("y", pt["y"]) - route[0]["y"]
                        lat_sign = 1.0 if (dx * rx + dy * ry) >= 0 else -1.0
                        act["spawn"] = {
                            "x": pt["x"] + lat_sign * 3.5 * rx,
                            "y": pt["y"] + lat_sign * 3.5 * ry,
                            "z": pt.get("z", 0.0) + 0.5,
                            "yaw": pt.get("yaw", 0.0),
                        }
                for ev in case.get("events") or []:
                    if ev.get("actor") == "side":
                        ev["id"] = "side_merges"
                        ev["action"] = {"type": "merge", "target": "ego_route"}
                        ev["trigger"] = {
                            "after": "lead_brakes", "delay_s": 0.4,
                            "min_ego_progress_m": 5, "min_ego_brake": 0.0,
                            "max_gap_m": 25.0,
                        }
                case["content_hash"] = interaction_hash(case)
                validate_case(case)
            elif family == "queue_occupy":
                # Position head at 45 m, tail at 33 m (two-car braking queue ahead), and
                # side at 15 m in the adjacent lane so side merges into the pocket behind tail.
                for act in case.get("actors") or []:
                    if act.get("id") == "head":
                        pose = json.loads(json.dumps(route[45]))
                        pose["z"] = pose.get("z", 0.0) + 0.5
                        act["spawn"] = pose
                    elif act.get("id") == "tail":
                        pose = json.loads(json.dumps(route[33]))
                        pose["z"] = pose.get("z", 0.0) + 0.5
                        act["spawn"] = pose
                    elif act.get("id") == "side":
                        pt = route[15]
                        yaw_rad = math.radians(pt.get("yaw", 0.0))
                        rx, ry = -math.sin(yaw_rad), math.cos(yaw_rad)
                        old_sp = act.get("spawn") or {}
                        dx = old_sp.get("x", pt["x"]) - route[0]["x"]
                        dy = old_sp.get("y", pt["y"]) - route[0]["y"]
                        lat_sign = 1.0 if (dx * rx + dy * ry) >= 0 else -1.0
                        act["spawn"] = {
                            "x": pt["x"] + lat_sign * 3.5 * rx,
                            "y": pt["y"] + lat_sign * 3.5 * ry,
                            "z": pt.get("z", 0.0) + 0.5,
                            "yaw": pt.get("yaw", 0.0),
                        }
                for ev in case.get("events") or []:
                    if ev.get("actor") == "side":
                        ev["id"] = "side_merges"
                        ev["action"] = {"type": "merge", "target": "ego_route"}
                        ev["trigger"] = {
                            "after": "tail_brakes", "delay_s": 0.2,
                            "min_ego_progress_m": 5, "min_ego_brake": 0.0,
                            "max_gap_m": 25.0,
                        }
                case["content_hash"] = interaction_hash(case)
                validate_case(case)
            return case
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"无法在当前地图编译 {family} 模板: {last_err}")


def run_search(args):
    """Framework command implementation for `campaign.py search`."""
    family = getattr(args, "family", None)
    perception = getattr(args, "perception", "ground_truth") or "ground_truth"
    axis = getattr(args, "axis", AXIS) or AXIS
    strategy = getattr(args, "strategy", "guided") or "guided"
    budget = getattr(args, "budget", None)
    seed = getattr(args, "seed", 42)
    runtime = None
    if family:
        from .suite_runtime import SuiteRuntime
        runtime = SuiteRuntime()
        template = _compile_family_template(runtime, family, seed=seed)
    else:
        template = Path(args.template)
        if not template.is_absolute():
            template = ROOT / template
        if not template.is_file():
            raise ValueError(f"模板缺失：{template}")
    fam_tag = f"_{family}" if family else ""
    perc_tag = f"_{perception}" if perception != "ground_truth" else ""
    default_name = (f"generated_{args.behavior}"
                    if (not family and perception == "ground_truth" and axis == AXIS and strategy == "guided")
                    else f"generated_{args.behavior}{perc_tag}{fam_tag}_{axis}_{strategy}")
    out_dir = Path(args.out) if args.out else ROOT / "outputs" / default_name
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    sut_name = getattr(args, "sut", None) or "BehaviorAgent"
    sut_kwargs_raw = getattr(args, "sut_kwargs", None)
    sut_kwargs = json.loads(sut_kwargs_raw) if sut_kwargs_raw else {}
    generator = Generator(template, policy_behavior=args.behavior,
                          policy_perception=perception,
                          warmup_s=args.warmup, target_speed_mps=args.target_speed,
                          axis=axis, out_dir=out_dir, runtime=runtime,
                          sut_name=sut_name, sut_kwargs=sut_kwargs)
    if family == "cut_in" and axis == "trigger_at_s" and args.hi > 5.0:
        from .suite_runtime import CUT_IN_VALID_TRIGGER_MAX_S
        print(f"警告：cut_in 的有效搜索上界是 {CUT_IN_VALID_TRIGGER_MAX_S} s"
              f"（NPC 实际仅 3.5 m/s，晚触发时事件无法完成），"
              f"本次 --hi={args.hi} 会产出大量 valid=False 的运行", flush=True)
    axis_y = getattr(args, "axis_y", None)
    if axis_y:
        lo_y = float(getattr(args, "lo_y", 0.0))
        hi_y = float(getattr(args, "hi_y", 10.0))
        steps_y = int(getattr(args, "steps_y", 3))
        summary = generator.search_2d(args.lo, args.hi, args.steps,
                                      axis_y, lo_y, hi_y, steps_y, budget=budget)
        print(f"\n== 2D 搜索: {args.behavior} | {axis} × {axis_y} ==")
        print(f"粗网格 {summary['coarse_grid']}，总仿真 {summary['total_evaluations']} 次，"
              f"碰撞 {summary['collisions']}，valuable {summary['valuable_count']}")
        print(f"SEARCH_2D: {out_dir / 'search_2d.json'}")
        return summary
    summary = generator.search(args.lo, args.hi, args.steps,
                               strategy=strategy, budget=budget, seed=seed)
    print(f"\n== {args.behavior} | perception={perception} | axis={axis} | strategy={strategy} ==")
    print(f"粗扫 {summary['scanned']} 次，总仿真 {summary['total_evaluations']} 次，"
          f"碰撞 {summary['collisions']}，valuable {summary['valuable']}，"
          f"互异签名 {summary['distinct_signatures']}，首发现步数 {summary['first_valuable_step']}")
    if not summary["bands"] and strategy == "guided":
        print("  未发现失败区间")
    for band in summary["bands"]:
        print(f"  失败区间 ≈ [{band['left_fail']}, {band['right_fail']}]")
        print(f"    左边界：{band['left_pass']} 通过 / {band['left_fail']} 失败")
        print(f"    右边界：{band['right_fail']} 失败 / {band['right_pass']} 通过")
        gaps = [run.get("gap_m") for run in summary["runs"]
                if run.get("collision") and run.get("gap_m") is not None]
        reqs = [run.get("required_decel_mps2") for run in summary["runs"]
                if run.get("collision") and run.get("required_decel_mps2") is not None]
        if gaps and reqs:
            print(f"    碰撞时判定间距 {min(gaps):.2f}–{max(gaps):.2f} m，"
                  f"所需减速度 {min(reqs):.2f}–{max(reqs):.2f} m/s²")
    print(f"SEARCH: {out_dir}")
    return summary


if __name__ == "__main__":
    raise SystemExit(main())
