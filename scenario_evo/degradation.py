"""Relative degradation against a cooperative reference.

The point of this module is a methodological one: absolute metrics such as "minimum RSS margin"
do not measure how hard a scenario is. A scenario in which every background car simply drives
away already yields very deep margins, because the ego accelerates towards a slower lead. What
is measurable is how much worse a generated run is than that cooperative reference, per metric,
with the direction normalised so that a positive delta always means "worse for the ego".
"""

# Scored metrics only. A +1 means a larger value is better for the ego.
# Window-normalised jerk is used instead of raw exposure: exposure is an accumulated count that
# grows with window length and saturates near the threshold, so it cannot be compared across
# windows (see EXPERIMENT_LEDGER L1.4 / L1.6 / L1.12).
METRICS = (
    ("jerk_exposure_fraction", -1),
    ("rms_jerk_mps3", -1),
    ("ego_progress_m", 1),
)

# Reported for transparency, never scored: the evidence does not support a direction.
#   min_rss_margin_m   ranks ego travel distance, not scenario difficulty (L0.1)
#   min_ttc_s          grows when the ego is blocked, i.e. reversed (L1.13)
#   min_box_ttc_s      missing-not-at-random: null in 21/21 adversarial records (L1.13)
#   lat_*              null in the same records, and a_lat = v*omega is 0 at standstill (L1.13)
#   max/p95 |jerk|     extreme-value statistics dominated by single-frame noise (L1.13)
DIRECTION_UNKNOWN = (
    "min_rss_margin_m", "min_ttc_s", "min_box_ttc_s", "lat_accel_exposure_s",
    "lat_jerk_exposure_s", "max_abs_jerk_mps3", "p95_abs_jerk_mps3", "jerk_exposure_s",
)

DEGRADATION_V1 = {
    "schema": "relative-degradation-v1",
    "note": "delta = 参照值 - 运行值（方向为 +1 的指标）或 运行值 - 参照值（方向为 -1 的指标）；"
            "正值恒为对自车更差。缺失测量不参与比较，也不计为变差。",
}


def degradation_vector(current, reference, metrics=METRICS):
    """Per-metric deltas where a positive value always means "worse than the reference"."""
    deltas, compared, worse = {}, 0, 0
    for metric, direction in metrics:
        left, right = current.get(metric), reference.get(metric)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            deltas[metric] = None
            continue
        delta = (right - left) if direction > 0 else (left - right)
        deltas[metric] = round(delta, 6)
        compared += 1
        if delta > 0:
            worse += 1
    return {"deltas": deltas, "compared": compared, "worse": worse}


def verdict(entry, metrics=METRICS):
    """Classify a comparison using only scored metrics.

    An earlier version tried to separate "safety only" from "comfort only", but the safety field
    it relied on is direction-unknown, so that split was a single bit in disguise (E1 finding).
    This version refuses to make a claim the scored set cannot support.
    """
    if not entry.get("compared"):
        return "uncompared"
    if entry["worse"] == 0:
        return "no_degradation"
    if entry["worse"] == entry["compared"]:
        return "all_scored_metrics_worse"
    return "partial_degradation"
