# 3. Scenario Value Criterion and 1D Counterfactual Rollout

> **Draft v1** — 供评审。正文英文（投稿语言），文末附中文「数字口径核对表」。

---

## 3.1 Problem setting and notation

An ego policy $\pi$ is evaluated on a road segment in CARLA. A *scenario* is a tuple
$\mathcal{S}=(\mathcal{R}, \mathcal{E}, \mathcal{A})$: a route $\mathcal{R}$ with arc-length
parameter $s$, a set of background actors $\mathcal{A}$ with scripted or reactive behaviour,
and a set of events $\mathcal{E}$ that are triggered by observable conditions
(ego progress, ego brake, inter-actor gap, or an explicit clock).

A run produces a 20 Hz trace of ground-truth states. Let $t^\*$ be the **hazard onset**:
the first frame at which a *dynamic* event (an actor's lateral manoeuvre, or an event that
depends on another event) starts; for families whose hazard exists from $t=0$
(e.g. a stationary obstacle), onset is the frame at which the occluding actor begins to move.

At $t^\*$ we observe the ego speed $v_e$, the ego-to-hazard clearance $g$, the hazard actor
$h$, and the hazard's own lateral offset $d_h$ in the ego's route frame.

**Central design commitment.** A collision is not evidence about $\pi$. A scenario is
*valuable* only if a competent reference driver could have avoided contact while $\pi$ did not.
Scenarios that are physically impossible to pass, or whose hazard motion is not kinematically
admissible, are **invalid tests**, not defects: counting them rewards a generator for
producing garbage.

---

## 3.2 Failure is event-only

We accept exactly two observable failure events:

- a CARLA `sensor.other.collision` event involving the ego, or
- a red-light violation of the ego route.

Proxy safety metrics — TTC, RSS margin, severity, jerk, minimum clearance — and
"stuck" are **excluded** from the verdict. Stagnation in particular is a *validity*
signal: an ego that correctly yields must not be scored as a failure.

```
ego_failed  ⇔  collision(ego) ∨ red_light_violation
```

---

## 3.3 Reference solvability: two escape branches

The reference driver has zero reaction delay but a finite actuation lag $t_\ell$, and may
escape either by braking or by steering out of the conflict corridor. Because the hazard may
move sideways, we do **not** use a speed-magnitude subtraction; we use the **projected
closing speed**

$$c \;=\; \frac{s_h(t^\*) - s_h(t^\*-k)}{k\,\Delta t}$$

estimated from the recorded trajectory of the hazard actor over the preceding frames.

Braking is feasible when the constant deceleration needed to null $c$ inside the *usable*
gap stays within the reference limit:

$$g_{\text{usable}} = g - c\,t_\ell,\qquad
a_{\text{req}} = \frac{c^{2}}{2\,g_{\text{usable}}},\qquad
a_{\text{req}} \le a_{\max},$$

with $t_\ell = 0.2\,\mathrm{s}$ and $a_{\max} = 8.0\,\mathrm{m/s^2}$.
Steering is feasible when the lateral manoeuvre time to clear the corridor fits the available
time, $t_{\text{lat}}(\Delta y) \le g/c$, under a lateral envelope $a_{\text{lat}} \le 3.0\,\mathrm{m/s^2}$.

**Analytic remark.** Below a threshold closing speed $c^\* = 23.467\,\mathrm{m/s}$ — obtained by
equating the brake-limited and steer-limited expressions at the constants of Table 1 —
braking dominates steering, so the braking branch is the informative one for urban scenarios.
The steering branch is retained because "no braking solution" does not imply "no solution".

```
reference_solvable  ⇔  (a_req ≤ a_max) ∨ steer_feasible
```

---

## 3.4 Lane-gated compliance counterfactual

A scenario can be physically unavoidable *for the ego's actual state* yet avoidable for an ego
that respected the law. We therefore ask a counterfactual: had the ego obeyed the posted speed
limit and kept a minimum same-lane headway at $t^\*$, would the hazard have been solvable?

Two guards make this counterfactual non-circular, and both were forced by measurement:

1. **Lane gate.** A minimum following headway is owed only to an actor *already in the ego's
   lane*. For an adjacent-lane cut-in the opponent sits a full lane away at onset
   ($|d_h| \approx 3.5\,\mathrm{m}$), and the projected clearance is a side-by-side distance,
   not a following distance. Accordingly tailgating is only admissible when
   $|d_h| < 0.5\,W_{\text{lane}}$; when lane membership is unknown we treat it as **false**
   (refuse the accusation rather than risk a false attribution).

2. **Speed-cut on the closing speed.** Because the required-deceleration formula ignores the
   ego speed once a projected closing speed is supplied, re-using the actual $c$ in the
   counterfactual makes the admissible and actual demands identical, so a *pure speeding*
   driver could never be identified. We therefore re-derive
   $c_{\text{adm}} = \max\big(0,\; c - (v_e - v_{\text{adm}})\big)$ with
   $v_{\text{adm}} = \min(v_e, v_{\text{limit}})$.

```
self_induced_unavoidable  ⇔  ¬actual_solvable ∧ adm_solvable ∧ (speeding ∨ tailgating)
```

`v_limit` is the **posted limit measured from the map's OpenDRIVE data** (Table 1), not a
constant of convenience; a per-case override `road_speed_limit_mps` is supported.

---

## 3.5 Physical consistency of the hazard

A collision caused by an opponent that teleports or exceeds tyre limits is not a test case.
We measure the opponent's motion from the simulator's own ground-truth acceleration vector,
projected onto the axes of the opponent's own heading, and require

- lateral peak $\le 3.0\,\mathrm{m/s^2}$,
- longitudinal deceleration peak $\le 10.0\,\mathrm{m/s^2}$ — the friction envelope
  ($\mu g \approx 9.81$), deliberately **not** the $8.0\,\mathrm{m/s^2}$ reference-driver
  assumption: conflating the two rejects legitimate full-braking manoeuvres, which we observed
  cluster at $8.2$–$8.5\,\mathrm{m/s^2}$;
- for **pedestrians** the longitudinal test is skipped: a pedestrian's deceleration at impact
  is a contact impulse, not a braking action (we measured $48.5\,\mathrm{m/s^2}$ in such runs).

Both series are median-filtered (3-sample) per actor, and the last 3 frames before contact are
excluded, because the contact impulse contaminates the difference.

```
physically_consistent  ⇔  a_lat ≤ 3.0  ∧  (a_dec ≤ 10.0 ∨ actor = pedestrian)
```

---

## 3.6 Verdict

$$\boxed{\;\text{valuable} \;=\; \text{ego\_failed} \;\wedge\;
(\text{reference\_solvable} \vee \text{self\_induced}) \;\wedge\; \text{physically\_consistent}\;}$$

Non-valuable outcomes are kept explicit rather than merged, so the filtering effect is
auditable: `not_a_failure`, `invalid_unavoidable` (no reference driver could pass),
`invalid_unphysical`, `invalid_run_not_executed` (the scenario never executed as designed),
and `unknown_no_onset`.

Defect attribution by demanded deceleration, with $a_{\text{comf}} = 4.0\,\mathrm{m/s^2}$:

| class | condition | reading |
|---|---|---|
| `decision_limited` | $a_{\text{req}} < a_{\text{comf}}$ | the ego did not react or anticipate; braking was never the bottleneck |
| `actuation_limited` | $a_{\text{comf}} \le a_{\text{req}} \le a_{\max}$ | execution margin is the binding constraint |
| `self_induced_unavoidable` | $\neg$`actual_solvable` but admissible state is solvable | the ego drove itself into a doomed state |

---

## 3.7 1D longitudinal counterfactual braking rollout

The closed forms above judge a single instant. To check that this does not manufacture
verdicts, we replay each run under an independent, continuous model:

1. keep the **recorded clearance series** to the hazard actor $h$ (per-actor clearance, not the
   global minimum over background actors);
2. replace the ego's position by the position it would occupy had it braked from $t^\*$ with
   the reference lag and deceleration;
3. report the minimum clearance over the remaining horizon.

For $t \le t_\ell$ the counterfactual ego travels $v_e t$; afterwards
$v_e t_\ell + v_e \tau - \tfrac12 a_{\max}\tau^2$ with $\tau = \min(t-t_\ell,\, v_e/a_{\max})$.

This is a **1D longitudinal** model: it re-times the ego along the route and reuses the
recorded lateral geometry. It is not a full 2D bounding-box replay, and we do not describe it
as one. Its role is a *consistency check on the closed form*, not a second ground truth.

---

## Table 1 — Physical envelope constants and provenance

Citation grade: **[P]** = primary, directly citable; **[W]** = weak citation, closed
standards cited as a *class* without clause numbers, backstopped by the sensitivity sweep of
Section 6.8.

| Symbol | Value | Grade | Provenance |
|---|---|---|---|
| $t_\ell$ actuation lag | $0.2\ \mathrm{s}$ | **[P]** | Shalev-Shwartz et al. (2017), RSS formal model, arXiv:1708.06374 |
| $a_{\max}$ reference braking | $8.0\ \mathrm{m/s^2}$ | **[W]** | typical operational/test range referenced in ISO 15622 / ISO 11270 / Euro NCAP AEB protocols |
| $a_{\text{lat}}$ lateral envelope | $3.0\ \mathrm{m/s^2}$ | **[W]** | same class (LKAS lateral-acceleration magnitude) |
| $a_{\text{comf}}$ comfortable braking | $4.0\ \mathrm{m/s^2}$ | **[P]** | RSS $a_{\min,\text{brake}}$ magnitude, arXiv:1708.06374; ISO 15622 ACC deceleration band |
| $a_{\text{dec}}$ opponent braking envelope | $10.0\ \mathrm{m/s^2}$ | **[P]** | $\mu g \approx 9.81$ with $\mu\approx1.0$; Gillespie (1992) *Fundamentals of Vehicle Dynamics*; Wong (2008) *Theory of Ground Vehicles* |
| $T_{\min}$ admissible headway | $1.0\ \mathrm{s}$ | **[W]** | typical operational range referenced in ISO 15622 / UN R157 (ALKS) |
| $v_{\text{limit}}$ posted limit | $17.8816\ \mathrm{m/s}$ | **[P]** | measured from the map's OpenDRIVE export: 40 mph is the lowest of the two posted tiers in `Town10HD_Opt` |
| $W_{\text{lane}}$ lane width | $3.5\ \mathrm{m}$ | **[P]** | measured from the same OpenDRIVE geometry |

---

## 数字口径核对表（供评审快速校验）

| 论文中出现的量 | 值 | 来源文件 |
|---|---|---|
| $t_\ell$ | 0.2 s | `scenario_evo/value.py` `PHYSICAL_LIMITS` |
| $a_{\max}$ | 8.0 m/s² | 同上 |
| $a_{\text{lat}}$ | 3.0 m/s² | 同上 |
| $a_{\text{comf}}$ | 4.0 m/s² | `COMFORTABLE_DECEL_MPS2` |
| $a_{\text{dec}}$（对手） | 10.0 m/s² | `opponent_decel_mps2` |
| $T_{\min}$ | 1.0 s | `admissible_min_headway_s` |
| $v_{\text{limit}}$ | 17.8816 m/s（40 mph） | `admissible_speed_limit_mps`，由 `map.to_opendrive()` 解析 |
| $W_{\text{lane}}$ | 3.5 m | `LANE_WIDTH_M` |
| 车道门控阈值 | 1.75 m | `0.5 × LANE_WIDTH_M` |
| $c^\*$ 转向/制动分界 | 23.467 m/s | `steering_threshold_closing_speed()` 实算 |
| 行人豁免 | 跳过纵向减速检查 | `motion_consistency(actor_kind="walker")` |

**待评审确认**：正文语言我按投稿目标选用了英文（便于直接投稿），中文核对表附后。
若你希望先以中文成稿再翻译，我改。
