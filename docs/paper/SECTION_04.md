# 4. Adaptive Boundary Search and Coverage Reporting

Evaluating a single simulation run through the staged funnel in Section 3 answers whether an observed failure is physically realizable and avoidable, but it does not specify how to allocate a fixed simulation budget across a continuous scenario parameter space. Uniform grid sweeps waste runs in deep safe or deep collision interiors, whereas proxy-driven fuzzers often conflate continuous risk surrogates (such as minimum TTC or RSS margins) with the failure oracle itself. This section describes how we decouple continuous search guidance from discrete verdicts (Section 4.1), locate failure boundaries in one and two parameter dimensions (Sections 4.2–4.3), verify discriminating boundary points under simulator non-determinism (Section 4.4), and aggregate valuable failures into a three-layer coverage report (Section 4.5).

## 4.1 Strict Isolation Between Search Guidance and Verdict

A central design invariant of our pipeline is that continuous guidance metrics may steer *where* the generator samples next, but may never enter *how* a completed run is judged. Concretely, after each simulation run finishes, a separate helper `search_guidance(result)` computes two auxiliary quantities from the recorded trajectory: the minimum ego-to-hazard clearance `min_clearance_m` and a continuous proximity score

$$
\mathrm{danger\_score} = \frac{1}{1 + \max(0, \mathrm{min\_clearance\_m})} + \mathbb{I}[\mathrm{min\_clearance\_m} \le 0].
$$

Higher values indicate closer approaches, with a unit step separating contact ($\mathrm{danger\_score} \ge 1$) from near-miss trajectories ($\mathrm{danger\_score} \in (0, 1)$).

The evaluation pipeline (`evaluate_result` and `classify`) never calls `search_guidance`, never reads `danger_score`, and never converts a small clearance or high surrogate risk into a failure verdict. Only physical contact (or explicit lane-violation events where defined) can trigger a failure, and only runs that survive the execution, physical-consistency, and solvability gates of Section 3 are counted as `valuable`. This separation prevents a common failure mode in search-based testing: optimizing a proxy objective until the generator exploits unphysical opponent maneuvers or declares near-misses to be defects.

## 4.2 One-Dimensional Guided Scan and Edge Bisection

For single-parameter families (such as trigger time $t_{\mathrm{trig}}$ in `cut_in`), the generator (`Generator.search`) supports three strategies under an identical simulation budget: uniform `grid`, `random`, and `guided`. The `guided` strategy proceeds in three stages:

1. **Coarse scan.** Evaluate a small set of evenly spaced anchor points spanning the configured parameter interval $[p_{\min}, p_{\max}]$.
2. **Guidance-assisted midpoint probing.** If the coarse scan yields no collision, the **single** coarse point with the highest `danger_score` is selected, and its two immediately adjacent midpoints (one half-step to the left and one half-step to the right, clipped to $[p_{\min}, p_{\max}]$) are each probed **once**. This is a fixed two-probe step rather than an iterative search: no further ranking, repetition, or early stopping is performed at this stage, and the subsequent edge bisection operates on the updated sample set.
3. **Edge bisection (`refine_edge`).** Once adjacent evaluated points exhibit opposite outcomes (one `valuable` failure and one `not_a_failure` or invalid boundary point), bisect the transition interval iteratively to narrow the failure boundary until either the parameter tolerance or the total run budget is reached.

Because `refine_edge` operates strictly on the discrete verdict returned by Section 3, unphysical regions (`invalid_unphysical`) and non-executing regions (`invalid_run_not_executed`) are never mistaken for safe behavior or merged into the valuable failure band.

## 4.3 Two-Dimensional Coupled Adaptive Refinement

Many urban conflict patterns depend on at least two interacting parameters—for example, initial lead-vehicle distance $d_{\mathrm{lead}}$ and opponent merge speed $v_{\mathrm{opp}}$ in `cutin_online`. For two-dimensional parameter spaces, `Generator.search_2d` allocates a fixed budget $B$ (in our experiments, $B = 14$ runs per policy profile) in two passes:

1. **Coarse grid.** Evaluate a $3 \times 3$ uniform grid (9 runs) covering the full rectangular parameter domain.
2. **Single-pass adaptive midpoint insertion.** Identify all 8-connected neighbor pairs on the coarse grid—horizontal $(1, 0)$, vertical $(0, 1)$, and diagonal $(1, 1), (1, -1)$—whose endpoints yield different **raw collision outcomes** (collision vs. no-collision). Each candidate transition pair is scored by the **maximum** `danger_score` of its two endpoints, and midpoints are inserted in descending score order until the budget $B$ is reached (up to 5 adaptive refinements when $B = 14$). Because the pair filter reads only the raw collision flag and never the downstream `valuable` verdict, the 2D refinement stage preserves the guidance–verdict isolation of Section 4.1.

**Cross-profile comparison rule.** Because adaptive refinement inserts profile-specific midpoints depending on where each policy's coarse transitions occur, the full set of $B$ evaluated coordinates differs across policies (e.g., an adaptive cell sampled for `cautious` may never be sampled for `aggressive`). Directly comparing raw failure counts over all $B$ points would therefore confound policy behavior with sampling geometry. When comparing multiple SUT profiles on the same 2D domain, we restrict aggregate failure-set comparisons to the **shared coordinate intersection** evaluated across all profiles, while using the profile-specific adaptive points solely to localize transition bands.

## 4.4 Two-Stage Statistical Verification Under Non-Determinism

As we document empirically in Section 6.9, fixed-step synchronous execution in CARLA 1.0 (Unreal Engine 5 Chaos physics) is not bitwise deterministic across repeated runs, and runs near a contact boundary can flip between collision and near-miss. Treating a single $N = 1$ boundary run as a deterministic threshold would therefore overstate precision.

To keep simulation cost tractable while maintaining statistical rigor, we adopt a two-stage reporting protocol:

- **Stage 1 (Localization, $N = 1$).** Run the 1D or 2D adaptive search once per policy to map the coarse failure region and identify candidate discriminating coordinates—specifically, witness cells where two policies disagree on the shared grid.
- **Stage 2 (Verification, $N = 5$).** Re-execute selected discriminating corner points $N = 5$ independent times per policy under identical configurations, recording both binary collision rates and continuous minimum clearances. Pairwise policy differences at each corner are tested with a two-sided Fisher exact test (exact $p = 0.0079$ for a $0/5$ vs. $5/5$ split), accompanied by a control pair where both policies are expected to agree ($p = 1.00$).

We deliberately refrain from claiming sub-decimeter boundary precision from $N = 1$ sweeps; instead, $N = 1$ maps the topology of the failure set, and $N = 5$ establishes whether a boundary shift between policies is statistically reproducible.

## 4.5 Three-Layer Coverage Reporting

Counting raw failures rewards redundant discoveries inside a single narrow parameter pocket. We therefore summarize all `valuable` runs in a three-layer report (`report.py`):

- **Layer 1 (Ontology and mechanism coverage).** We define a 10-family urban scenario ontology (`ALL_FAMILIES`) crossed with the 3 defect classes from Section 3 (`decision_limited`, `actuation_limited`, `self_induced_unavoidable`), yielding 30 mechanism slots. Layer 1 reports how many families (out of 10) and mechanism slots (out of 30) contain at least one `valuable` failure.
- **Layer 2 (Discretized defect signatures).** Within each covered `(family, defect_class)` pair, we discretize each `valuable` run into a structural signature capturing the coarse kinematic regime at hazard onset—specifically, initial gap binned via `GAP_BINS = (5, 10, 15, 20, 30)` m and speed-ratio binned in 25% steps. Deduplicating identical signatures prevents repeated hits in the same kinematic cell from inflating diversity.
- **Layer 3 (Auxiliary diversity and binning sensitivity).** To summarize how evenly valuable failures distribute across signatures, we report Shannon entropy $H$ (in nats) and the Chao1 richness estimator as **auxiliary descriptive statistics** rather than primary claims. Because discretized signature counts depend on bin edges, we also recompute signature richness under an alternative finer binning (`ALT_GAP_BINS = (4, 8, 12, 16, 24)` m and 20% speed-ratio steps) and report both counts side by side.
