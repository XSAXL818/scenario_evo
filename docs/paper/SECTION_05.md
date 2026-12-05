# 5. Experimental Setup

This section specifies the simulator environment, system under test (SUT), scenario ontology, and frozen dataset scope used for all quantitative results in Section 6.

## 5.1 Simulator, Map, and Execution Configuration

All experiments are executed in **CARLA 1.0** (build `1.0-6c726a4a3`, Unreal Engine 5 Chaos physics) in fixed-step synchronous mode with step size $\Delta t = 0.05\text{ s}$ ($20\text{ Hz}$). Each episode runs for a fixed horizon of $12\text{–}18\text{ s}$ depending on scenario complexity ($12.0\text{ s}$ in the initial `cut_in` sweep prior to re-anchoring, $15.0\text{ s}$ in post-fix `cut_in` verification, and $16\text{–}18\text{ s}$ for multi-actor urban maneuvers).

All scenarios run on **`Town10HD_Opt`**, a dense urban map with a nominal lane width of $W_{\mathrm{lane}} = 3.5\text{ m}$. We extract posted speed limits directly from the map's OpenDRIVE definition rather than assuming a constant urban default: across the 23 roads with explicit speed-limit records in `Town10HD_Opt`, 19 are signed at $40\text{ mph}$ ($17.8816\text{ m/s}$) and 4 at $50\text{ mph}$ ($22.3520\text{ m/s}$). Unless otherwise noted, background opponent vehicles use the `tesla.model3` blueprint, and crossing pedestrians use CARLA's standard walker blueprint.

## 5.2 System Under Test (SUT)

We evaluate CARLA's official **`BehaviorAgent`** under its three built-in driving profiles: **`cautious`**, **`normal`**, and **`aggressive`**. The three profiles share the same underlying rule-based planning and PID tracking architecture, differing in target speed cap, speed-limit offset, safety time-to-collision margin, and following distance. By default, the SUT operates with ground-truth actor state perception from the simulator; in `cutout_reveal`, we additionally evaluate a line-of-sight occluded mode (`los_occluded`) in which the stationary downstream obstacle is masked until the occluding lead vehicle clears the visual ray.

Two implementation details of `BehaviorAgent` bear directly on experimental interpretation (Section 6.10 and Section 7.2):
1. `BehaviorAgent` clamps its target speed to $\min(\text{max\_speed},\; v_{\mathrm{limit}} - \text{speed\_lim\_dist})$, which prevents even the `aggressive` profile from exceeding the OpenDRIVE speed limits of `Town10HD_Opt`.
2. Although the generator records a `--target-speed` parameter in each case specification and the evaluator checks admissible speed limits against OpenDRIVE, the current runner does not override `BehaviorAgent`'s internal `max_speed` cap.

## 5.3 Scenario Ontology and Parameter Axes

Our evaluation ontology (`ALL_FAMILIES`) comprises 10 urban conflict families spanning lateral merges, longitudinal braking queues, occlusion reveals, and pedestrian crossings. Table 2 summarizes each family, its conflict mechanism, primary search axes, and status in the frozen dataset.

**Table 2.** Scenario ontology (`ALL_FAMILIES`) and status in the frozen dataset.

| Family | Conflict Mechanism | Primary Parameter Axes | Frozen Status |
|---|---|---|---|
| `cut_in` | Single adjacent-lane NPC merges in front of ego | Trigger time $t_{\mathrm{trig}}$ (s) | Covered (7 valuable) |
| `cutin_online` | Distant same-lane blocker plus adjacent-lane side merge | Lead distance $d_{\mathrm{lead}}$ (m), opponent speed $v_{\mathrm{opp}}$ (m/s) | Covered (20 valuable) |
| `queue_occupy` | Two-car same-lane braking queue plus third NPC occupying adjacent pocket | Trigger/gap timing, queue deceleration | Covered (12 valuable) |
| `brake_then_merge` | Lead vehicle brakes sharply while adjacent NPC reactively merges into ego's lane | Lead brake timing, merge offset | Covered (6 valuable) |
| `pedestrian_cross` | Roadside walker steps into ego's path with a $0.6\text{ s}$ cosine speed ramp | Trigger distance / time | Covered (3 valuable) |
| `cutout_reveal` | Lead occluder executes a cosine-ramp lane change ($3.5\text{ m}$ over $2.8\text{ s}$, lookahead $14\text{ m}$, $\text{steer} \le 0.35$) to reveal a stationary obstacle | Occluder evade trigger distance $d_{\mathrm{evade}}$ (m) | Structural negative (0 valuable) |
| `lead_brake` | Single lead vehicle hard braking | Brake timing / deceleration | Absorbed into `brake_then_merge` |
| `stopped_vehicle` | Unoccluded stationary vehicle in ego's lane | Initial longitudinal gap | Uncovered in v1 |
| `queue_chain` | Multi-vehicle cascading braking wave | Inter-vehicle spacing, brake cascade | Uncovered in v1 |
| `platoon_release` | Lead platoon accelerates away exposing downstream hazard | Release delay, downstream gap | Uncovered in v1 |

**Physical-unit note on `cut_in` v1.** In the frozen `cut_in` v1 configuration, the merging NPC's nominal speed parameter is $12.6\text{ km/h}$ ($3.5\text{ m/s}$), whereas the ego cruises near $7.2\text{ m/s}$. Because the ego overtakes the slower adjacent NPC within roughly $5\text{ s}$, trigger times $t_{\mathrm{trig}} \ge 6.0\text{ s}$ are structurally unreachable even after fixing the merge target anchor (Section 6.2). Rather than retroactively altering the frozen v1 semantics, we retain the v1 specification, guard `cut_in` with an explicit validity warning threshold `CUT_IN_VALID_TRIGGER_MAX_S = 5.0` s, and separate faster-NPC merges for future work.

## 5.4 Frozen Dataset Scope and Evaluation Protocols

To prevent silent data drift across iterative code audits, all aggregate statistics in Section 6 are computed over a **frozen scan** (`results/coverage_report.json`) restricted exclusively to formal experiment directories, excluding exploratory scratch runs and legacy artifacts with missing family metadata.

- **Main frozen scan:** $231$ examined runs across formal directories ($228$ after full deduplication across non-valuable runs; all $48$ `valuable` runs are strictly deduplicated and gated on `valid = True`).
- **2D policy phase maps (`cutin_online`):** Three independent adaptive runs of `Generator.search_2d`—one each for `cautious`, `normal`, and `aggressive`—under an equal budget of $B = 14$ runs per profile ($42$ runs total), yielding $12$ shared coordinates across all three profiles.
- **Corner reproducibility verification:** $N = 5$ independent repetitions per profile at two complementary witness coordinates—Corner A $(d_{\mathrm{lead}}, v_{\mathrm{opp}}) = (10.0, 7.5)$ and Corner B $(16.0, 4.5)$—totaling $30$ verification runs, plus $5$ targeted repeats on the archived `gen_normal_t9` case and a substepping-lock control (`0.01 s` $\times 10$ substeps) to diagnose UE5 Chaos non-determinism.
- **Zero-simulation post-hoc validations:** All $137$ runs with recorded hazard trajectories are cross-checked against the closed-loop 1D braking rollout (`rollout.py`), and the solvability sensitivity grid sweeps $20$ parameter pairs across $t_l \in [0.10, 0.30]\text{ s}$ and $a_{\max} \in [6.0, 9.0]\text{ m/s}^2$ directly over the frozen trajectories without invoking CARLA.
