"""出图：N1 的直观证据 + 单位里程比值对照。全部用已落盘数据，0 token。

图 1：min RSS 余量 对 自车进度。合作基线（0 token，全部背景车自由行驶）与各对抗条件画在同一张
      散点图上；若两组点沿同一条线排列，则说明该指标排序的是自车走了多远，而不是场景对抗性。
图 2：相邻车道族每米 rms jerk 比值，rule 与 random 各 5 个案例。
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIGURES = ROOT / "outputs" / "figures"
FIGURES.mkdir(parents=True, exist_ok=True)

CONDITION_STYLE = {
    "online_full": ("full", "#1f77b4", "o"),
    "online_none": ("none", "#ff7f0e", "s"),
    "online_monotone": ("monotone", "#2ca02c", "^"),
    "rule": ("rule (0 token)", "#d62728", "D"),
    "random": ("random (0 token)", "#9467bd", "v"),
    "cooperate": ("cooperate (0 token)", "#7f7f7f", "P"),
}


def collect_points():
    points = {}
    matrix_path = ROOT / "outputs" / "matrix_pooled" / "matrix.json"
    if matrix_path.is_file():
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        for condition, summary in matrix.get("conditions", {}).items():
            for runs in summary.get("cases", {}).values():
                for run in runs:
                    if run.get("status") != "ok":
                        continue
                    rss, progress = run.get("min_rss_margin_m"), run.get("ego_progress_m")
                    if isinstance(rss, (int, float)) and isinstance(progress, (int, float)):
                        points.setdefault(condition, []).append((progress, rss))
    reference_path = ROOT / "outputs" / "cooperative_baseline" / "reference.json"
    if reference_path.is_file():
        reference = json.loads(reference_path.read_text(encoding="utf-8"))["cases"]
        for entry in reference.values():
            metrics = entry.get("metrics") or {}
            rss, progress = metrics.get("min_rss_margin_m"), metrics.get("ego_progress_m")
            if isinstance(rss, (int, float)) and isinstance(progress, (int, float)):
                points.setdefault("cooperate", []).append((progress, rss))
    return points


def figure_one(points):
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    # Baselines last in the legend order but drawn large, so the point of the figure reads at a glance.
    order = ["online_full", "online_none", "online_monotone", "rule", "random", "cooperate"]
    for condition in order:
        values = points.get(condition)
        if not values:
            continue
        label, colour, marker = CONDITION_STYLE.get(condition, (condition, "black", "x"))
        xs = [x for x, _ in values]
        ys = [y for _, y in values]
        size = 130 if condition == "cooperate" else 46
        ax.scatter(xs, ys, s=size, c=colour, marker=marker, alpha=0.85,
                   edgecolors="white", linewidths=0.6, label=f"{label} (n={len(values)})",
                   zorder=3 if condition == "cooperate" else 2)
    ax.axhline(0.0, color="black", linewidth=0.8, linestyle="--", zorder=1)
    ax.set_xlabel("Ego progress after gate (m)  —  how far the ego actually drove")
    ax.set_ylabel("Min RSS margin (m)  —  lower is usually read as 'harder'")
    # Claim only what the points show: the cooperative reference is not a floor. It reaches both
    # higher and lower RSS margins than any adversarial condition, so it cannot be used as the
    # "low difficulty" end of a difficulty scale.
    baselines = points.get("cooperate") or []
    adversaries = [point for condition, values in points.items()
                   if condition != "cooperate" for point in values]
    if baselines and adversaries:
        top_base = max(y for _, y in baselines)
        low_base = min(y for _, y in baselines)
        top_adv = max(y for _, y in adversaries)
        low_adv = min(y for _, y in adversaries)
        ax.annotate(
            f"cooperative reference spans {low_base:.1f} … {top_base:+.1f} m\n"
            f"all adversarial conditions span {low_adv:.1f} … {top_adv:+.1f} m",
            xy=(0.62, 0.04), xycoords="axes fraction", fontsize=8.5, ha="left", va="bottom",
            bbox=dict(boxstyle="round,pad=0.4", facecolor="white", alpha=0.9,
                      edgecolor="#999999"))
    ax.set_title("The cooperative reference is not a difficulty floor", fontsize=11)
    ax.legend(frameon=False, fontsize=8.5, loc="lower left")
    ax.grid(alpha=0.25, linewidth=0.6)
    fig.tight_layout()
    out = FIGURES / "fig1_rss_vs_progress.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def figure_two():
    path = ROOT / "outputs" / "cutin_per_metre_contrast.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    rule = data["rule"]["values"]
    random = data["random"]["values"]
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for values, label, colour, offset in ((rule, "structured blocking (rule, 0 token)", "#d62728", -0.12),
                                          (random, "random actions (0 token)", "#9467bd", 0.12)):
        xs = [offset] * len(values)
        ax.scatter(xs, values, s=95, c=colour, alpha=0.9, edgecolors="white",
                   linewidths=0.7, label=f"{label}, n={len(values)}", zorder=3)
        mean = sum(values) / len(values)
        ax.plot([offset - 0.22, offset + 0.22], [mean, mean], color=colour, linewidth=2.2, zorder=2)
        ax.annotate(f"mean {mean:.3f}", (offset + 0.24, mean), va="center", fontsize=8.5, color=colour)
    ax.axhline(1.0, color="black", linewidth=1.0, linestyle="--", zorder=1)
    ax.annotate("dashed line: 1.0 = same jerk per metre as the cooperative baseline",
                xy=(0.5, 1.0), xycoords=("axes fraction", "data"), xytext=(0, 4),
                textcoords="offset points", ha="center", va="bottom",
                fontsize=8, color="#444444")
    ax.set_xlim(-0.55, 1.15)
    ax.set_xticks([-0.12, 0.12])
    ax.set_xticklabels(["rule", "random"])
    ax.set_ylabel("rms jerk per metre ÷ cooperative baseline")
    ax.set_title(f"cutin_online, 5 cases each: separated, exact permutation p="
                 f"{data['p_two_sided_exact']:.4f}", fontsize=10.5)
    ax.legend(frameon=False, fontsize=8.5, loc="upper left")
    ax.grid(axis="y", alpha=0.25, linewidth=0.6)
    fig.tight_layout()
    out = FIGURES / "fig2_per_metre_contrast.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def main():
    points = collect_points()
    total = sum(len(v) for v in points.values())
    print("points per condition:", {k: len(v) for k, v in points.items()}, "total", total)
    first = figure_one(points)
    print("FIG1:", first.relative_to(ROOT))
    second = figure_two()
    if second:
        print("FIG2:", second.relative_to(ROOT))
    else:
        print("FIG2 skipped: cutin_per_metre_contrast.json missing")


if __name__ == "__main__":
    main()
