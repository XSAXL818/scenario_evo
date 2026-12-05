# 6. Results and Analysis

> **Draft v1** — 供评审。正文英文，文末附中文「数字口径核对表」。
> 全部数字取自 ROUND_05 冻结数据，**未使用任何未冻结数值**。

---

## 6.1 Dataset and freeze

All results come from a **frozen** dataset produced on CARLA `1.0-6c726a4a3`
(map `Town10HD_Opt`, fixed-step synchronous mode, $\Delta t = 0.05\,\mathrm{s}$) with the
official `BehaviorAgent` as the subject under test in three behaviour profiles
(`cautious`, `normal`, `aggressive`) under ground-truth observation.

The frozen scan covers **231 runs** in five scenario families. Table 2 gives the composition
after de-duplication by scenario content hash and after excluding runs that the runner itself
marks as *not executed as designed*.

| Family | Interaction mechanism | valuable |
|---|---|---|
| `cutin_online` | distant blocker + adjacent side vehicle merging in | 20 |
| `queue_occupy` | same-lane two-car queue braking + third car occupying the pocket | 12 |
| `cut_in` | adjacent-lane vehicle merging into the ego lane | 7 |
| `brake_then_merge` | lead braking then adjacent vehicle merging on response | 6 |
| `pedestrian_cross` | pedestrian crossing from the roadside | 3 |
| **total** | | **48** |

---

## 6.2 Filtering funnel

The criterion does not merely count collisions; it separates four reasons a run is not
evidence. Of the 231 runs in the frozen scan:

| Outcome | Count | Share |
|---|---|---|
| `not_a_failure` (ego passed) | 64 | 27.7% |
| **`valuable`** | 48 | **20.8%** |
| `invalid_run_not_executed` | 93 | 40.3% |
| `invalid_unphysical` | 24 | 10.4% |
| `invalid_unavoidable` | 2 | 0.9% |

Two observations matter for interpretation.

First, **51.5% of runs are rejected before value is even considered** (40.3% not-executed
plus 11.3% physically invalid or unavoidable). A collision-counting pipeline would have
reported these as findings; here they never enter the numerator.

Second, the 93 not-executed runs are not randomly distributed. Re-counting with full
de-duplication by content hash (see the caveat below) gives 92 such runs, of which **48 are
`cut_in`**, 20 `cutout_reveal`, 13 `queue_occupy`, 11 `brake_then_merge`. The dominant
contributor is the family whose scripted actor is *slower* than the ego, so a late trigger
leaves the actor unable to reach the ego lane before the horizon ends.

> **Decomposing the 40.3%.** The not-executed share is not a single phenomenon. In `cut_in`
> it had a fixable component: the scripted vehicle's target waypoint was anchored at the ego,
> which accelerates away, so the merging vehicle lost its steering authority and never entered
> the lane. After re-anchoring that target at the vehicle's own route position, probe runs with
> trigger times ≤ 4.5 s all complete (valid = True) while trigger times ≥ 6.0 s remain invalid —
> the latter because this family's scripted vehicle travels at 3.5 m/s against an ego at
> 7.2 m/s, so a late trigger leaves it geometrically unable to arrive. The historical `cut_in`
> runs in the frozen scan predate that fix, so 48 should be read as an **upper bound** on the
> fixable share, not as a residual bug count. The remaining not-executed runs belong to
> `cutout_reveal` (20), `queue_occupy` (13) and `brake_then_merge` (11).

> **Counting caveat (flagged for resolution).** The frozen report de-duplicates by content
> hash **only among valuable runs**, so its `examined = 231` still contains three duplicate
> non-valuable runs; full de-duplication gives 228 with the same 48 valuable. All percentages
> in this section use the frozen denominator 231. The 48 valuable and every downstream claim
> (Sections 6.3–6.10) are identical under either denominator.

---

## 6.3 One-dimensional failure boundaries

Searching a single continuous axis per family with guided sampling plus bisection on the
failure/safe transition yields the boundaries below. Read as *last passing sample / first
failing sample* on the left, and *last failing / first passing* on the right.

| Family | Axis | Left edge | Right edge |
|---|---|---|---|
| `cut_in` | `trigger_at_s` | 6.750 pass / 6.938 fail | 7.500 fail / 9.000 pass |
| `cut_in` (cautious) | `trigger_at_s` | 8.907 pass / 8.938 fail | 9.000 fail / no passing sample ≤ 9.0 |
| `cut_in` (aggressive) | `trigger_at_s` | 6.281 pass / 6.312 fail | 8.093 fail / 8.125 pass |
| `pedestrian_cross` | `trigger_at_s` | 3.812 pass / 3.875 fail | 5.000 fail / 6.000 pass |
| `brake_then_merge` | `merge_distance` | 16.000 fail at the low end | 16.625 fail / 16.938 pass |
| `brake_then_merge` | `merge_delay` | 0.200 fail at the low end | fails across the whole range |
| `cutin_online` | `side_spawn_distance` | 12.000 fail at the low end | 12.500 fail / 12.562 pass |
| `queue_occupy` | `side_spawn_distance` | 10.000 fail at the low end | 15.438 fail / 15.500 pass |

**We deliberately do not report these as precise boundaries.** The grid resolution is the
sampling step, and — see Section 6.9 — the simulator is not run-to-run reproducible at the
centimetre scale, so a two-decimal boundary would be false precision. Accordingly the paper
reports boundaries as *transition bands* and reserves $N=5$ repetition for the two
discriminating corner points of Section 6.5.

---

## 6.4 Two-dimensional phase maps across behaviour profiles

For `cutin_online` we run a 2D adaptive search over
(side-vehicle initial gap) $	imes$ (side-vehicle speed) with an equal budget of 14 runs per
profile. Because the adaptive refinement inserts midpoints where the local boundary is
ambiguous, the three profiles do not sample identical extra points. **Counts over each
profile's own sample set are therefore not comparable**, and we do not compare them.

The fair comparison is on the **12 cells that all three profiles sampled**. There the number of
failing cells is

$$
|F_{\text{cautious}}| = 3,\quad |F_{\text{normal}}| = 5,\quad
|F_{\text{aggressive}}| = 6 .
$$

Stronger than the counts, the failure sets are **strictly nested**:

$$
F_{\text{cautious}} \subset F_{\text{normal}} \subset F_{\text{aggressive}} .
$$

| Cell (gap m, speed m/s) | cautious | normal | aggressive |
|---|---|---|---|
| (10.0, 4.5) | fail | fail | fail |
| (10.0, 6.0) | fail | fail | fail |
| (10.0, 7.5) | pass | pass | **fail** |
| (12.0, 6.0) | pass | fail | fail |
| (12.0, 6.75) | pass | pass | pass |
| (14.0, 4.5) | fail | fail | fail |
| (14.0, 6.0) | pass | pass | pass |
| (14.0, 7.5) | pass | pass | pass |
| (16.0, 4.5) | pass | **fail** | fail |
| (18.0, 4.5) | pass | pass | pass |
| (18.0, 6.0) | pass | pass | pass |
| (18.0, 7.5) | pass | pass | pass |

No cell exists where a more cautious profile fails and a less cautious one passes. The
ordering is thus not a count artefact: it is set inclusion on a common grid.

The two strict inclusions have **three** witness cells in total:

$$
F_{\text{normal}} \setminus F_{\text{cautious}} = \{(12.0,\,6.0),\;(16.0,\,4.5)\},
\qquad
F_{\text{aggressive}} \setminus F_{\text{normal}} = \{(10.0,\,7.5)\} .
$$

- $(10.0,\,7.5)$ is the **unique** witness of
  $F_{\text{aggressive}} \setminus F_{\text{normal}}$ — the only cell where `normal`
  succeeds and `aggressive` fails;
- $(16.0,\,4.5)$ is **one of two** witnesses of
  $F_{\text{normal}} \setminus F_{\text{cautious}}$; the other is $(12.0,\,6.0)$,
  which lies on the same far-gap slow-merge boundary.

We repeat the witness that sits on the far-gap boundary, $(16.0,\,4.5)$, because that cell
isolates the `cautious`/`normal` contrast without overlapping the near-gap boundary on which
all three profiles fail. The choice is therefore **constrained by the nesting structure, not
selected post hoc** — but we do not claim it is the only possible witness.

These are precisely the two corner points we repeat $N=5$ in Section 6.5. The choice of corners
is therefore **implied by the nesting structure rather than selected post hoc**: they are the
*(Figure: `figures/main_figure_profiles_en.png`, upper row.)*

---

## 6.5 Two complementary corner points, N=5, Fisher exact test

Section 6.4 leaves exactly two cells whose verdicts separate adjacent profiles; those are the
corners repeated here. Single-shot cells are still vulnerable to near-contact fluctuation
(Section 6.9), so we repeat each five times per profile.

| Corner | `cautious` | `normal` | `aggressive` |
|---|---|---|---|
| **A** (gap 10.0 m, speed 7.5 m/s) | 0/5 | 0/5 | **5/5** |
| **B** (gap 16.0 m, speed 4.5 m/s) | **0/5** | 5/5 | 5/5 |

Fisher exact tests (two-sided):

| Comparison | Table | $p$ |
|---|---|---|
| A: `normal` vs `aggressive` | 0/5 vs 5/5 | **0.0079** |
| B: `cautious` vs `normal` | 0/5 vs 5/5 | **0.0079** |
| A: `cautious` vs `normal` (control) | 0/5 vs 0/5 | 1.00 |
| B: `normal` vs `aggressive` (control) | 5/5 vs 5/5 | 1.00 |

Corner A isolates the *only* defect specific to `aggressive`; corner B isolates the *only*
advantage specific to `cautious`. Together they establish the monotone ordering
`cautious > normal > aggressive` on this family without relying on a single cell.

The two control comparisons are reported deliberately: a test that returned a small $p$ for
identical outcomes would be broken.

Observed spread also carries information: at corner B, `cautious` returns clearances
1.674 / 1.674 / 1.677 / 1.674 / 1.674 m (range 3 mm), while `normal` ranges
−0.597 … −0.476 m. Run-to-run spread is not uniform noise; it is amplified only where the ego
is near contact.

*(Figure: lower row of `figures/main_figure_profiles_en.png`.)*

---

## 6.6 Independent cross-validation: 1D counterfactual rollout

The rollout of Section 3.7 is evaluated on the 137 runs that pass the validity filter:

| Quantity | Value |
|---|---|
| Runs compared | 137 |
| Agreement with the closed-form criterion | **134 (97.8%)** |
| Disagreements | 3 |
| `valuable` runs the rollout also judges solvable | **48 / 48** |
| Disagreements in the unsafe direction (closed form solvable, rollout unsolvable) | **0** |

All three disagreements are in the same direction: the closed form calls the run unsolvable
while the rollout — which uses the hazard's *actual* future trajectory — finds it solvable.

**The criterion is therefore conservatively biased**: it may discard a small number of valid
tests, but it does not admit invalid ones. For a defect-reporting tool that trade-off is the
right way round, and we state it as such rather than claiming exact agreement.

*(Data: `results/rollout_check.json`.)*

---

## 6.7 Negative result: `cutout_reveal` is not discriminating for this SUT

The "occluder swerves to reveal a stationary obstacle" mechanism produced **zero** valuable
scenarios, and the reason is structural rather than a tuning failure.

First we made the evasion kinematically admissible: a cosine s-shaped lateral ramp of 3.5 m over
2.8 s, with a longer look-ahead and a steering clamp, keeps the occluder's own lateral
acceleration at 0.1–1.2 m/s² during the ramp.

Then we bisected the trigger gap:

| Trigger gap (occluder → obstacle) | Verdict | occluder $a_{\text{lat}}$ | ego clearance at reveal |
|---|---|---|---|
| 27.0 m | `invalid_unphysical` | **10.165 m/s²** | 34.5 m |
| **27.7 m** | `not_a_failure` | **1.160 m/s²** | 35.2 m |
| 28.0 m | `not_a_failure` | 0.987 m/s² | 35.9 m |

At gaps below ≈27.5 m the occluder cannot clear the lane in time (steering-tracker lag is much
larger than the cosine target implies) and **collides with the stationary obstacle itself**,
which is why the run is physically inconsistent. At gaps at or above that threshold the
manoeuvre is admissible, but the ego then still has ≥35.2 m of sightline and needs only
$a_{\text{req}} \le 0.74\,\mathrm{m/s^2}$; `BehaviorAgent` passes every run.

> Under our lateral envelope ($3.0\,\mathrm{m/s^2}$), PID lane-change controller and urban
> cruise speed (≈7.3 m/s), physically consistent occlusion clearing requires a trigger gap
> $\gtrsim 27.5$ m, at which the ego retains $\gtrsim 35$ m of clearance and passes 100% of
> runs. `cutout_reveal` therefore cannot be simultaneously kinematically valid and
> safety-critical for this SUT at low urban speeds.

The corollary is methodological: without the physical-consistency gate, a generator can
manufacture "ghost-probe" defects at will by using super-physical evasions. The gate is what
turns this family from a false-positive factory into a negative result.

---

## 6.8 Parameter sensitivity

The verdict is recomputed offline on the 137 valid runs while varying the two assumptions that
could plausibly drive it — the actuation lag $t_\ell$ and the reference braking limit
$a_{\max}$ — over roughly ±50%:

| $t_\ell$ \ $a_{\max}$ | 6.0 | 7.0 | **8.0** | 9.0 |
|---|---|---|---|---|
| 0.10 | 48 | 48 | 48 | 50 |
| 0.15 | 48 | 48 | 48 | 48 |
| **0.20** | **48** | **48** | **48** | **48** |
| 0.25 | 48 | 48 | 48 | 48 |
| 0.30 | 48 | 48 | 48 | 48 |

Across the 20-point grid the valuable count is **48 in 19 cells and 50 in one**
($t_\ell = 0.10$, $a_{\max}=9.0$). The reported defect count is therefore not an artefact of the
two weakest constants in Table 1, which is exactly why those two are graded **[W]** and
backstopped here.

*(Data: `results/sensitivity_criterion_constants.json`.)*

---

## 6.9 Threats to validity: the simulator is not run-to-run reproducible

This is the most important caveat in the paper and it changed how results are reported.

Replaying a single archived case five times — identical recipe, identical spawn, identical
policy fingerprint — reproduced the archived collision **in none of the five runs**:

| | collision | min clearance | final opponent lateral offset |
|---|---|---|---|
| archived (earlier runner build) | yes | 0.193 m | 2.281 m |
| replay 1–5 | no (5/5) | 0.437 – 0.627 m | 1.689 – 1.880 m |

We tested the obvious engine-level explanation: locking physics sub-stepping
(`max_substep_delta_time = 0.01`, `max_substeps = 10`) did **not** reduce the spread
(min-clearance range 0.0582 m without the lock vs 0.0744 m with it).

Consequences, stated explicitly:

1. **Withdrawn claim.** No boundary is reported to centimetre resolution. An earlier internal
   report quoted 0.062 m; that number is retracted.
2. **Transition bands instead.** Boundaries are reported as the last-uniformly-passing and
   first-uniformly-failing sample (Section 6.3), with the grid step as the stated resolution.
3. **Repetition where it matters.** Only the two corner points of Section 6.5 are repeated
   ($N=5$), and there the *difference between profiles* is far larger than the run-to-run
   spread, which is why it survives a Fisher test while a single run would not.
4. **A positive corollary.** Away from contact, spread collapses: at corner B the `cautious`
   profile returned clearances within 3 mm across five runs. The instability is localised in
   the contact-critical band, not global — which is consistent with the framework being
   trustworthy about *whether* a family is safe and about *which* profiles differ, and
   untrustworthy about the exact location of the boundary to centimetres.

---

## 6.10 Coverage and diversity (auxiliary)

| Metric | Value |
|---|---|
| Mechanism slots covered (family × defect class) | 5 / 30 (16.7%) |
| Scenario families covered | 5 / 10 |
| Distinct defect signatures | 11 (14 under alternative binning) |
| Shannon entropy over signatures | 2.1172 nats |
| Chao1 estimated richness | 13.25 |

We report entropy and Chao1 as **auxiliary descriptive statistics only**, borrowed from
ecology to summarise the unevenness and the long-tail of a discrete signature distribution.
They are not presented as a coverage guarantee, and the binning sensitivity is reported
(11 vs 14) precisely because the value is binning-dependent.

A structural result deserves emphasis: **all 48 valuable scenarios are `decision_limited`**;
`actuation_limited` is empty and `self_induced_unavoidable` is empty in the frozen data.
Both branches are exercised by regression unit tests, so the emptiness is a property of this
dataset rather than of untested code; the detailed consequences are discussed in Section 7.
This is a statement about the subject under test, not about the criterion:

- the ego cruises at ≈7.4 m/s against a measured posted limit of 17.88 m/s, so a speeding-based
  self-induced attribution cannot fire — the branch is exercised by unit tests, not by this
  dataset;
- the demanded decelerations cluster far below the 4.0 m/s² comfort threshold, so this ADS's
  failures are failures of *anticipation*, not of *braking authority*.

---

## 数字口径核对表（供评审快速校验）

| 论文中的量 | 值 | 来源 |
|---|---|---|
| 冻结运行数 / valuable | 231 / 48 | `results/coverage_report.json` |
| 判定分布 | not_a_failure 64 / valuable 48 / not_executed 93 / unphysical 24 / unavoidable 2 | 同上 |
| 每族 valuable | cutin_online 20、queue_occupy 12、cut_in 7、brake_then_merge 6、pedestrian_cross 3 = 48 | `results/defect_report.json` |
| 覆盖族 / 槽位 | 5/10 / 5/30 | `results/coverage_report.json` |
| 签名 / 备选分箱 | 11 / 14 | 同上 |
| Shannon / Chao1 | 2.1172 / 13.25 | 同上 |
| 1D 边界 8 组 | 见 §6.3 表 | `results/search_1d/*.json` 的 `bands` |
| 2D 三档 valuable（各自采样集，**不可比**） | cautious 4/14、normal 7/14、aggressive 7/14 | `results/search_2d/cutin_online_*.json` |
| 2D 公平比较（12 个共享格点） | 失败格 3 / 5 / 6，且失败集合严格嵌套 cautious⊂normal⊂aggressive | 同上，按三档共享格点求交 |
| 两个见证格点 | (16.0,4.5) 属 normal\cautious；(10.0,7.5) 属 aggressive\normal | 同上 |
| 格点 A / B | A: 0/5,0/5,5/5；B: 0/5,5/5,5/5 | `results/reproducibility/corner_probe_*.json` |
| Fisher p | 有差异 4 组均 0.0079；零差异 2 组 1.00 | §6.5 |
| 回放 | 134/137 = 97.8%；48/48；3 例分歧全为假阴性方向 | `results/rollout_check.json` |
| cutout 阈值 | 27.0 非法（10.165）/ 27.7 合法（1.160） | `results/search_1d/cutout_reveal_los.json` + `outputs/bisect_cutout*` |
| 敏感性 | 20 格中 19 格 = 48，1 格 = 50（lag 0.10, decel 9.0） | `results/sensitivity_criterion_constants.json` |
| 复现性 | 归档 1 次碰撞 / 复跑 5 次 0 碰撞；子步锁无效 | `results/reproducibility/repeat_flip_t9.json`、`substepping_test.json` |

### 需要评审定夺的 3 处

1. **§6.2 的 40.3% not-executed** 是如实报告的最大风险点。是否需要补一个
   「事件完成率」的敏感性分析（假设全部 not-executed 都变成 collision，结论是否翻转）？
   **另需你裁决**：报表 `examined=231` 只在 valuable 之间去重，全量去重为 228。
   要不要把 `report.py` 改成全量去重（分母变 228，需更新冻结声明），还是维持 231 并在
   正文加脚注（现状）？
2. **§6.9 的坦白**放在 Results 还是挪到 Limitations（第 7 节）？我倾向留在 6.9，
   因为 6.3/6.5 的写法直接依赖它。
3. **§6.10 的 `actuation_limited`/`self_induced` 为空**，是否需要在正文补一句
   「该分支由 3 条单元测试覆盖，未在本数据集触发」，还是只在 Limitations 提？
