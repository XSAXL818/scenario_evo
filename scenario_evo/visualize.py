"""框架内建可视化与 CARLA 关键帧渲染模块（campaign.py visualize）。

将已跑出的有价值测试场景（scenario.json + result.json）及可选的 CARLA 相机录制帧（frames/）
渲染为：
1. CARLA 仿真相机 4 关键帧实拍图（巡航预热 -> 危险触发 Onset -> 制动反应延迟 -> 碰撞接触）；
2. 俯视时空演化 + 速度/间距/反事实参考策略避碰包络对比图（直观对比当前主车失败 vs 合格策略可解）；
3. 二维耦合参数空间的可解性-失败相图（2D Solvability-Failure Phase Diagram）。
"""
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from .config import ROOT  # noqa: E402
from .report import _resolve_case  # noqa: E402
from .value import (  # noqa: E402
    COMFORTABLE_DECEL_MPS2,
    PHYSICAL_LIMITS,
    classify_defect,
    evaluate_result,
)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def _counterfactual_clearance_curve(trace, onset_idx, gap0, closing0, req_decel, lag_s=0.2, dt=0.05):
    """Compute the counterfactual longitudinal gap curve if reference policy brakes at req_decel after lag_s."""
    times = []
    gaps = []
    for k in range(onset_idx, len(trace)):
        tau = max(0.0, (k - onset_idx) * dt)
        if tau <= lag_s:
            g = max(0.0, gap0 - closing0 * tau)
        else:
            tb = tau - lag_s
            stop_t = closing0 / max(req_decel, 1e-6) if req_decel > 0 else 999.0
            tb_eff = min(tb, stop_t)
            g = max(0.0, gap0 - closing0 * lag_s - closing0 * tb_eff + 0.5 * req_decel * (tb_eff ** 2))
        times.append(float(trace[k].get("time_s", k * dt)))
        gaps.append(g)
    return times, gaps


def _find_onset_index(trace, family):
    for idx, row in enumerate(trace):
        if family == "brake_then_merge":
            started = row.get("started_events") or {}
            if "merge_on_response" in started:
                return idx
        elif row.get("event_triggered"):
            return idx
    return 0


def build_carla_keyframe_strip(frames_dir, trace, family, case_id, out_path, collision_time_s=None):
    """Select 4 milestone frames from CARLA RGB camera frames and stitch a 2x2 or 1x4 annotated strip."""
    frames_dir = Path(frames_dir)
    pngs = sorted(frames_dir.glob("frame_*.png"))
    if len(pngs) < 4:
        return None
    n = len(pngs)
    total_t = float(trace[-1].get("time_s", (n - 1) * 0.1)) if trace else (n - 1) * 0.1
    onset_idx = _find_onset_index(trace, family) if trace else int(n * 0.4)
    onset_t = float(trace[onset_idx].get("time_s", total_t * 0.45)) if trace else total_t * 0.45
    coll_t = float(collision_time_s) if isinstance(collision_time_s, (int, float)) else total_t

    def t_to_frame_idx(target_t):
        if total_t <= 1e-6:
            return 0
        ratio = max(0.0, min(1.0, target_t / total_t))
        return max(0, min(n - 1, int(round(ratio * (n - 1)))))

    warmup_t = max(0.5, onset_t * 0.55)
    mid_t = 0.5 * (onset_t + coll_t)
    milestones = [
        (t_to_frame_idx(warmup_t), f"(1) 预热跟驰阶段 t={warmup_t:.2f}s"),
        (t_to_frame_idx(onset_t), f"(2) 危险触发瞬间 Onset t={onset_t:.2f}s"),
        (t_to_frame_idx(mid_t), f"(3) 迫近与反应延迟 t={mid_t:.2f}s"),
        (max(0, n - 2), f"(4) 碰撞发生瞬间 Contact t={coll_t:.2f}s"),
    ]
    # Ensure strictly distinct indices when possible
    used = []
    final_milestones = []
    for idx, title in milestones:
        while idx in used and idx + 1 < n:
            idx += 1
        used.append(idx)
        final_milestones.append((idx, title))

    imgs = [Image.open(pngs[idx]).convert("RGB") for idx, _ in final_milestones]
    w, h = imgs[0].size
    pad = 16
    header_h = 46
    canvas_w = w * 2 + pad * 3
    canvas_h = (h + header_h) * 2 + pad * 3
    canvas = Image.new("RGB", (canvas_w, canvas_h), (18, 22, 28))
    draw = ImageDraw.Draw(canvas)
    font_paths = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ]
    font_file = next((p for p in font_paths if p.is_file()), None)
    font = ImageFont.truetype(str(font_file), 22) if font_file else ImageFont.load_default()

    for i, ((_, title), img) in enumerate(zip(final_milestones, imgs)):
        row, col = divmod(i, 2)
        x0 = pad + col * (w + pad)
        y0 = pad + row * (h + header_h + pad)
        is_contact = i == 3
        banner_color = (150, 28, 28) if is_contact else ((36, 92, 156) if i == 1 else (38, 46, 58))
        draw.rounded_rectangle((x0, y0, x0 + w, y0 + header_h - 4), radius=6, fill=banner_color)
        draw.text((x0 + 14, y0 + 8), f"{case_id} [{family}]  {title}", fill=(250, 250, 250), font=font)
        canvas.paste(img, (x0, y0 + header_h))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    return out_path


def plot_scenario_diagnostics(result_path, out_path=None, case_path=None):
    """Plot a 3-panel diagnostic figure for one scenario result.json:
    Panel A: 2D Bird's-Eye Spatial Trajectory (Ego vs Opponent(s), Onset & Collision markers)
    Panel B: Speed & Ego Brake Response vs Time
    Panel C: Actual Clearance Collapse vs Counterfactual Reference Policy Braking Envelope
    """
    result_path = Path(result_path)
    data = json.loads(result_path.read_text(encoding="utf-8"))
    case = (json.loads(Path(case_path).read_text(encoding="utf-8"))
            if case_path and Path(case_path).is_file()
            else _resolve_case(result_path, data))
    val = evaluate_result(data, case)
    defect = classify_defect(
        val.get("required_decel_mps2"),
        self_induced_unavoidable=bool(val.get("self_induced_unavoidable")),
    )
    family = (case.get("recipe") or {}).get("family") or (data.get("recipe") or {}).get("family") or "unknown"
    case_id = data.get("case_id") or case.get("id") or result_path.parent.name
    trace = data.get("trace") or []
    if not trace:
        raise ValueError(f"结果文件缺少轨迹 trace: {result_path}")

    dt = float(case.get("dt", 0.05))
    onset_idx = _find_onset_index(trace, family)
    onset_t = float(trace[onset_idx].get("time_s", onset_idx * dt))
    coll_t = data.get("collision_time_s")
    times = [float(r.get("time_s", i * dt)) for i, r in enumerate(trace)]

    # Relative longitudinal & lateral trajectory in ego route frame
    ego_prog = [float(r.get("progress_m", 0.0)) for r in trace]
    ego_lat = [float(r.get("lateral_offset_m", 0.0)) for r in trace]
    ego_speed = [float(r.get("ego_speed_mps", 0.0)) for r in trace]
    ego_brake = [float(r.get("ego_brake", 0.0)) for r in trace]
    clearances = [float(r.get("clearance_proxy_m", 0.0)) for r in trace]

    multi = isinstance(trace[0].get("actors"), dict)

    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.8))
    ax_map, ax_spd, ax_gap = axes

    # --- Panel A: Bird's-Eye Trajectory in Route Coordinates ---
    ax_map.axhspan(-1.75, 1.75, color="#e8eef5", alpha=0.7, label="主车车道 (±1.75m)")
    ax_map.axhline(1.75, color="#8899aa", linestyle="--", linewidth=0.9)
    ax_map.axhline(-1.75, color="#8899aa", linestyle="--", linewidth=0.9)
    ax_map.plot(ego_prog, ego_lat, color="#1f77b4", linewidth=2.5, label="主车 (Ego) 轨迹")
    ax_map.scatter([ego_prog[onset_idx]], [ego_lat[onset_idx]], color="#ff7f0e", s=85, zorder=5,
                   marker="^", label=f"主车@Onset (t={onset_t:.2f}s)")
    ax_map.scatter([ego_prog[-1]], [ego_lat[-1]], color="#d62728", s=110, zorder=6,
                   marker="X", label="碰撞位置 (Collision)")

    if multi:
        actor_colors = {"lead": "#2ca02c", "merging": "#d62728", "occluder": "#9467bd", "obstacle": "#8c564b"}
        actor_ids = list((trace[0].get("actors") or {}).keys())
        for aid in actor_ids:
            a_prog = [float(r["progress_m"]) + float((r.get("actors", {}).get(aid) or {}).get("longitudinal_m", 0.0))
                      for r in trace]
            a_lat = [float((r.get("actors", {}).get(aid) or {}).get("lateral_m", 0.0)) for r in trace]
            c = actor_colors.get(aid, "#d62728")
            ax_map.plot(a_prog, a_lat, color=c, linewidth=2.2, linestyle="-.", label=f"背景车 [{aid}] 轨迹")
            ax_map.scatter([a_prog[onset_idx]], [a_lat[onset_idx]], color=c, s=75, marker="o", zorder=5)
            ax_map.scatter([a_prog[-1]], [a_lat[-1]], color=c, s=95, marker="s", zorder=6)
    else:
        n_prog = [float(r.get("progress_m", 0.0)) + float(r.get("npc_longitudinal_m", 0.0)) for r in trace]
        n_lat = [float(r.get("npc_lateral_m", 0.0)) for r in trace]
        opp_label = "行人 (Walker) 轨迹" if family == "pedestrian_cross" else "切入背景车 (NPC) 轨迹"
        ax_map.plot(n_prog, n_lat, color="#d62728", linewidth=2.2, linestyle="-.", label=opp_label)
        ax_map.scatter([n_prog[onset_idx]], [n_lat[onset_idx]], color="#ff7f0e", s=80, marker="o",
                       zorder=5, label=f"对手@Onset (t={onset_t:.2f}s)")
        ax_map.scatter([n_prog[-1]], [n_lat[-1]], color="#d62728", s=100, marker="s", zorder=6)

    ax_map.set_xlabel("沿路线纵向位置 s (m)")
    ax_map.set_ylabel("相对主车车道横向偏移 d (m)")
    ax_map.set_title(f"(a) 道路俯视时空轨迹 [{family}]", fontsize=11, fontweight="bold")
    ax_map.legend(loc="best", fontsize=8, frameon=True)
    ax_map.grid(alpha=0.25)

    # --- Panel B: Speed & Ego Brake ---
    ax_spd.plot(times, ego_speed, color="#1f77b4", linewidth=2.2, label="主车速度 v_ego (m/s)")
    if multi:
        for aid in (trace[0].get("actors") or {}).keys():
            a_spd = [float((r.get("actors", {}).get(aid) or {}).get("speed_mps", 0.0)) for r in trace]
            ax_spd.plot(times, a_spd, linestyle="--", linewidth=1.8, label=f"背景车 [{aid}] 速度 (m/s)")
    else:
        n_spd = [float(r.get("npc_speed_mps", 0.0)) for r in trace]
        ax_spd.plot(times, n_spd, color="#2ca02c", linestyle="--", linewidth=1.8, label="对手速度 v_opp (m/s)")

    ax_spd.fill_between(times, 0, [b * 8.0 for b in ego_brake], color="#d62728", alpha=0.18,
                        label="主车制动踏板 (brake×8)")
    ax_spd.axvline(onset_t, color="#ff7f0e", linestyle=":", linewidth=1.6, label=f"危险触发 Onset ({onset_t:.2f}s)")
    if isinstance(coll_t, (int, float)):
        ax_spd.axvline(float(coll_t), color="#d62728", linestyle="-", linewidth=1.6,
                       label=f"发生碰撞 ({float(coll_t):.2f}s)")
    ax_spd.set_xlabel("仿真时间 t (s)")
    ax_spd.set_ylabel("速度 (m/s) / 归一化制动")
    ax_spd.set_title("(b) 主车速度与滞后制动响应", fontsize=11, fontweight="bold")
    ax_spd.legend(loc="best", fontsize=8, frameon=True)
    ax_spd.grid(alpha=0.25)

    # --- Panel C: Actual Clearance vs Counterfactual Reference Policy ---
    ax_gap.plot(times, clearances, color="#d62728", linewidth=2.4, label="主车实际最小间距 (最终碰撞=0m)")
    req_decel = val.get("required_decel_mps2")
    gap0 = val.get("gap_m")
    closing0 = val.get("closing_speed_mps")
    if isinstance(req_decel, (int, float)) and isinstance(gap0, (int, float)) and isinstance(closing0, (int, float)):
        eff_req = min(float(req_decel), PHYSICAL_LIMITS["decel_mps2"])
        cf_t, cf_g = _counterfactual_clearance_curve(
            trace, onset_idx, float(gap0), float(closing0), max(eff_req, COMFORTABLE_DECEL_MPS2 * 0.6),
            lag_s=PHYSICAL_LIMITS["actuation_lag_s"], dt=dt
        )
        ax_gap.plot(cf_t, cf_g, color="#2ca02c", linewidth=2.4, linestyle="--",
                    label=f"合格参考策略制动轨迹 (a_req={req_decel:.2f} m/s² ≤ 8.0)")
    ax_gap.axvline(onset_t, color="#ff7f0e", linestyle=":", linewidth=1.6)
    ax_gap.axhline(0.0, color="black", linewidth=0.9)
    info_box = (
        f"判定: {val.get('verdict')} ({defect['class']})\n"
        f"Onset间距: {gap0} m | 接近速度: {closing0} m/s\n"
        f"避碰所需减速度: {req_decel} m/s² (极限 {PHYSICAL_LIMITS['decel_mps2']} m/s²)\n"
        f"对手峰值横加: {(val.get('motion') or {}).get('max_lateral_accel_mps2')} m/s²"
    )
    ax_gap.annotate(info_box, xy=(0.04, 0.58), xycoords="axes fraction", fontsize=8.3,
                    bbox=dict(boxstyle="round,pad=0.4", facecolor="#fffdf5", edgecolor="#ccaa44", alpha=0.94))
    ax_gap.set_xlabel("仿真时间 t (s)")
    ax_gap.set_ylabel("车距 / 净空余量 (m)")
    ax_gap.set_title("(c) 实际碰撞轨迹 vs 合格策略反事实避碰", fontsize=11, fontweight="bold")
    ax_gap.legend(loc="upper right", fontsize=8, frameon=True)
    ax_gap.grid(alpha=0.25)

    fig.suptitle(f"有价值测试场景物理诊断：{case_id}  |  场景族：{family}  |  缺陷归因：{defect['class']}",
                 fontsize=12.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    if out_path is None:
        out_path = ROOT / "outputs" / "figures" / f"diag_{family}_{case_id}.png"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_2d_phase_diagram(phase_json_path, out_path=None):
    """Render a 2D Solvability-Failure Phase Diagram from a 2D search JSON artifact."""
    phase_json_path = Path(phase_json_path)
    data = json.loads(phase_json_path.read_text(encoding="utf-8"))
    axis_x = data["axis_x"]
    axis_y = data["axis_y"]
    runs = [r for r in data.get("runs", []) if r.get("ok")]

    fig, (ax_phase, ax_req) = plt.subplots(1, 2, figsize=(13.6, 5.4))

    styles = {
        "not_a_failure": ("安全通过区 (Safe / No Failure)", "#2ca02c", "o", 85),
        "valuable:decision_limited": ("有价值缺陷：决策/反应受限 (Decision-Limited)", "#d62728", "s", 115),
        "valuable:actuation_limited": ("有价值缺陷：制动能力边界 (Actuation-Limited)", "#ff7f0e", "D", 115),
        "valuable:self_induced_unavoidable": ("有价值缺陷：主车自致不可避 (Self-Induced)", "#9467bd", "^", 120),
        "invalid_unsolvable": ("无效测试：物理不可解 (Unsolvable)", "#7f7f7f", "X", 95),
        "invalid_unphysical": ("无效测试：对手违反运动学 (Unphysical)", "#bcbd22", "v", 85),
    }

    grouped = {}
    for r in runs:
        v = r.get("verdict")
        dc = r.get("defect_class")
        key = f"valuable:{dc}" if v == "valuable" and dc else v
        grouped.setdefault(key, []).append(r)

    for key, (label, color, marker, sz) in styles.items():
        pts = grouped.get(key) or []
        if not pts:
            continue
        xs = [float(p["x"]) for p in pts]
        ys = [float(p["y"]) for p in pts]
        ax_phase.scatter(xs, ys, c=color, marker=marker, s=sz, alpha=0.9,
                         edgecolors="black", linewidths=0.7, label=f"{label} (n={len(pts)})", zorder=4)

    # Also plot any remaining categories
    for key, pts in grouped.items():
        if key in styles:
            continue
        xs = [float(p["x"]) for p in pts]
        ys = [float(p["y"]) for p in pts]
        ax_phase.scatter(xs, ys, c="#333333", marker="P", s=75, alpha=0.75, label=f"{key} (n={len(pts)})")

    ax_phase.set_xlabel(f"参数轴 X: {axis_x}")
    ax_phase.set_ylabel(f"参数轴 Y: {axis_y}")
    ax_phase.set_title(f"(a) 二维参数空间可解性-失败相图 [{data.get('family')}]", fontsize=11, fontweight="bold")
    ax_phase.legend(loc="best", fontsize=8, frameon=True)
    ax_phase.grid(alpha=0.28)

    # --- Right panel: Required deceleration contour / scatter heatmap ---
    valid_req = [r for r in runs if isinstance(r.get("required_decel_mps2"), (int, float))]
    if valid_req:
        xs = [float(r["x"]) for r in valid_req]
        ys = [float(r["y"]) for r in valid_req]
        reqs = [min(float(r["required_decel_mps2"]), 12.0) for r in valid_req]
        sc = ax_req.scatter(xs, ys, c=reqs, cmap="YlOrRd", s=125, edgecolors="black", linewidths=0.7, vmin=0.0, vmax=9.0)
        cb = fig.colorbar(sc, ax=ax_req)
        cb.set_label("避碰所需减速度 a_req (m/s², 截断于12)")
        for r in valid_req:
            req_val = float(r["required_decel_mps2"])
            tag = f"{req_val:.1f}" + ("*" if r.get("collision") else "")
            ax_req.annotate(tag, (float(r["x"]), float(r["y"])), textcoords="offset points",
                            xytext=(0, 7), ha="center", fontsize=7.5)

    ax_req.set_xlabel(f"参数轴 X: {axis_x}")
    ax_req.set_ylabel(f"参数轴 Y: {axis_y}")
    ax_req.set_title("(b) 物理可解性需求分布 (数字=a_req m/s², *=主车碰撞)", fontsize=11, fontweight="bold")
    ax_req.grid(alpha=0.28)

    fig.suptitle(
        f"二维耦合自适应搜索相图：{data.get('family')} ({axis_x} × {axis_y})  |  "
        f"总运行={len(runs)}  |  有价值场景={data.get('valuable_count', 0)}",
        fontsize=12.5, fontweight="bold", y=1.01
    )
    fig.tight_layout()
    if out_path is None:
        out_path = phase_json_path.parent / "phase_diagram_2d.png"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return out_path


def _fisher_two_sided(a, b, c, d):
    """Two-sided Fisher exact test for a 2x2 table [[a,b],[c,d]]."""
    from math import comb
    n = a + b + c + d
    row1, col1 = a + b, a + c
    def prob(x):
        return comb(row1, x) * comb(n - row1, col1 - x) / comb(n, col1)
    observed = prob(a)
    total = 0.0
    lo = max(0, col1 - (n - row1))
    hi = min(row1, col1)
    for x in range(lo, hi + 1):
        pr = prob(x)
        if pr <= observed + 1e-12:
            total += pr
    return round(min(1.0, total), 6)


_FIG_TEXT = {
    "zh": {
        "safe": "安全", "valuable": "有价值缺陷", "unphysical": "物理非法", "other": "其他",
        "level1": "低/中/高巡航档", "xlabel": "侧车初始纵向距离 (m)",
        "ylabel": "侧车速度 (m/s)",
        "sub": "{sk}/{sn} 共享格失败（共 {k}/{n}）",
        "suptitle": "跨 ADS 策略的安全边界偏移：三档 2D 相图 + 两个互补判别格点的 N=5 统计",
        "rate_title": "碰撞率与 Fisher 精确检验（相邻单调对比）",
        "rate_ylabel": "碰撞率 p_fail", "rate_xlabel": "判别格点",
        "profiles_legend": "主车策略档位",
        "clr_title": "最小净距（N=5；点=单次，误差棒=均值±标准差）",
        "clr_ylabel": "最小净距 (m)", "collision_zone": "碰撞区 (净距 < 0)",
        "corner_col": "{lab}\n{prof}",
    },
    "en": {
        "safe": "Safe", "valuable": "Valuable defect", "unphysical": "Kinematic violation",
        "other": "Other",
        "level1": "ADS behaviour profile", "xlabel": "Side vehicle initial longitudinal gap (m)",
        "ylabel": "Side vehicle speed (m/s)",
        "sub": "{sk}/{sn} shared ({k}/{n} total)",
        "suptitle": ("Safety-boundary shift across ADS behaviour profiles: three 2D phase "
                     "maps and N=5 statistics at two complementary corner points"),
        "rate_title": "Collision rate and Fisher exact tests (adjacent monotone pairs)",
        "rate_ylabel": "Collision rate p_fail", "rate_xlabel": "Corner point",
        "profiles_legend": "ADS behaviour profile",
        "clr_title": ("Minimum clearance (N=5; dots = single runs, bars = mean ± sd)"),
        "clr_ylabel": "Minimum clearance (m)", "collision_zone": "Collision zone (clearance < 0)",
        "corner_col": "{lab}\n{prof}",
    },
}


def plot_profile_discrimination(phase_jsons, corner_jsons, out_path=None, lang="zh"):
    """论文主图：上排三档 2D 相图（3 等宽），下排碰撞率与最小净距（2 等宽）。

    phase_jsons:  {"cautious"|"normal"|"aggressive": path}
    corner_jsons: [{"label":.., "path":..}, ...]
    lang:         "zh" 或 "en"（英文投稿图）
    """
    import json as _json
    from pathlib import Path as _Path

    t = _FIG_TEXT.get(lang) or _FIG_TEXT["zh"]
    profiles = ("cautious", "normal", "aggressive")
    colors = {"cautious": "#2ca02c", "normal": "#1f77b4", "aggressive": "#d62728"}

    # 严格对齐的双行满铺：6 列网格，上排 3 张各占 2 列，下排 2 张各占 3 列。
    fig = plt.figure(figsize=(17.5, 10.2))
    gs = fig.add_gridspec(2, 6, height_ratios=[1.0, 0.86], hspace=0.42, wspace=0.52)

    # 先全部载入，才能求出三档共享格点（子图标题需与 §6.4 的共享格点口径一致）
    phase_data = {}
    for prof in profiles:
        pth = phase_jsons.get(prof)
        if pth and _Path(pth).is_file():
            phase_data[prof] = _json.loads(_Path(pth).read_text(encoding="utf-8"))
    shared_cells = None
    if len(phase_data) == len(profiles):
        cell_sets = [{(r["x"], r["y"]) for r in d.get("runs", []) if r.get("ok")}
                     for d in phase_data.values()]
        shared_cells = set.intersection(*cell_sets)

    # ---------- 上排：三档 2D 相图 ----------
    for col, prof in enumerate(profiles):
        ax = fig.add_subplot(gs[0, col * 2: col * 2 + 2])
        d = phase_data.get(prof)
        if d is None:
            ax.set_axis_off(); ax.set_title(prof + ": missing", fontsize=10); continue
        runs = [r for r in d.get("runs", []) if r.get("ok")]
        for verdict, colour, marker, label in (
                ("not_a_failure", "#2ca02c", "o", t["safe"]),
                ("valuable", "#d62728", "s", t["valuable"]),
                ("invalid_unphysical", "#bcbd22", "v", t["unphysical"])):
            pts = [r for r in runs if r.get("verdict") == verdict]
            if pts:
                ax.scatter([r["x"] for r in pts], [r["y"] for r in pts], c=colour,
                           marker=marker, s=100, edgecolors="black", linewidths=0.6,
                           label=label, zorder=3)
        other = [r for r in runs if r.get("verdict") not in
                 ("not_a_failure", "valuable", "invalid_unphysical")]
        if other:
            ax.scatter([r["x"] for r in other], [r["y"] for r in other], c="#7f7f7f",
                       marker="P", s=70, label=t["other"], zorder=2)

        # 两个主图格点：空心圈 + 标注挪到右下方，避免压住标题首字母
        for cx, cy, name in ((10.0, 7.5, "A"), (16.0, 4.5, "B")):
            ax.scatter([cx], [cy], s=300, facecolors="none", edgecolors="black",
                       linewidths=1.9, zorder=4)
            ax.annotate(name, (cx, cy), textcoords="offset points", xytext=(9, -15),
                        fontsize=11.5, fontweight="bold", zorder=5,
                        annotation_clip=False)

        # 留出标注与圈的空间
        ys = [r["y"] for r in runs]
        xs = [r["x"] for r in runs]
        if ys and xs:
            ax.set_ylim(min(ys) - 0.55, max(ys) + 0.30)
            ax.set_xlim(min(xs) - 0.7, max(xs) + 0.7)

        n_val = sum(1 for r in runs if r.get("verdict") == "valuable")
        if shared_cells:
            n_shared = len(shared_cells)
            n_val_shared = sum(1 for r in runs
                               if (r["x"], r["y"]) in shared_cells
                               and r.get("verdict") == "valuable")
        else:
            n_shared, n_val_shared = len(runs), n_val
        ax.set_title(f"{prof} — " + t["sub"].format(
                        sk=n_val_shared, sn=n_shared, k=n_val, n=len(runs)),
                     fontsize=10.5, fontweight="bold", color=colors[prof], pad=9)
        ax.set_xlabel(t["xlabel"], fontsize=9.5)
        ax.set_ylabel(t["ylabel"], fontsize=9.5)
        ax.tick_params(labelsize=9)
        ax.grid(alpha=0.25)
        if col == 0:
            shared_handles, shared_labels = ax.get_legend_handles_labels()

    # 整图共享图例：放在总标题下方，三张相图都不再各自放图例，避免遮挡数据点
    if shared_handles:
        fig.legend(shared_handles, shared_labels, loc="upper center", ncol=len(shared_labels),
                   fontsize=9, frameon=True, bbox_to_anchor=(0.5, 0.943))

    corners = [(c["label"], _json.loads(_Path(c["path"]).read_text(encoding="utf-8")))
               for c in corner_jsons if _Path(c["path"]).is_file()]

    # ---------- 下排左：碰撞率 + 相邻单调对比的 Fisher 检验 ----------
    ax_rate = fig.add_subplot(gs[1, 0:3])
    width = 0.26
    for ci, (label, data) in enumerate(corners):
        for pi, prof in enumerate(profiles):
            rows = data["results"].get(prof) or []
            n = len(rows)
            k = sum(1 for r in rows if r.get("collision"))
            ax_rate.bar(ci + (pi - 1) * width, k / max(1, n), width * 0.9,
                        color=colors[prof], edgecolor="black", linewidth=0.6,
                        label=prof if ci == 0 else None)
            ax_rate.text(ci + (pi - 1) * width, k / max(1, n) + 0.04, "%d/%d" % (k, n),
                         ha="center", fontsize=9, fontweight="bold")
    ax_rate.set_ylim(0, 1.68)
    ax_rate.set_xticks(range(len(corners)))
    ax_rate.set_xticklabels([c[0] for c in corners], fontsize=9.5)
    ax_rate.set_xlabel(t["rate_xlabel"], fontsize=9.5)
    ax_rate.set_ylabel(t["rate_ylabel"], fontsize=9.5)
    ax_rate.set_title(t["rate_title"], fontsize=11, fontweight="bold", pad=9)
    ax_rate.grid(alpha=0.25, axis="y")
    ax_rate.tick_params(labelsize=9)
    ax_rate.legend(title=t["profiles_legend"], fontsize=8.5, title_fontsize=8.5,
                   frameon=True, loc="upper right", ncol=1)

    # 相邻单调对比：A 用 normal vs aggressive，B 用 cautious vs normal
    pairs = {
        0: ("normal", "aggressive"),   # A 点
        1: ("cautious", "normal"),     # B 点
    }
    lines = []
    for ci, (label, data) in enumerate(corners):
        pa, pb = pairs.get(ci, ("cautious", "aggressive"))
        ra, rb = data["results"].get(pa) or [], data["results"].get(pb) or []
        ka = sum(1 for r in ra if r.get("collision"))
        kb = sum(1 for r in rb if r.get("collision"))
        na, nb = len(ra), len(rb)
        pval = _fisher_two_sided(ka, na - ka, kb, nb - kb)
        lines.append("%s: %s %d/%d vs %s %d/%d  (p=%.4f)"
                     % (label, pa, ka, na, pb, kb, nb, pval))
    ax_rate.text(0.02, 0.985, "\n".join(lines), transform=ax_rate.transAxes,
                 fontsize=8.4, va="top", ha="left",
                 bbox=dict(boxstyle="round,pad=0.42", facecolor="#fffdf5",
                           edgecolor="#ccaa44", alpha=0.96))

    # ---------- 下排右：最小净距（含分组分隔与碰撞区底纹）----------
    ax_clr = fig.add_subplot(gs[1, 3:6])
    xs, labels = [], []
    for ci, (label, data) in enumerate(corners):
        for pi, prof in enumerate(profiles):
            rows = data["results"].get(prof) or []
            clrs = [r["min_clr"] for r in rows if r.get("min_clr") is not None]
            if not clrs:
                continue
            mean = sum(clrs) / len(clrs)
            sd = (sum((v - mean) ** 2 for v in clrs) / max(1, len(clrs) - 1)) ** 0.5
            x = ci * 4 + pi
            xs.append(x); labels.append(t["corner_col"].format(lab=label, prof=prof))
            ax_clr.errorbar(x, mean, yerr=sd, fmt="o", markersize=10,
                            color=colors[prof], capsize=5, linewidth=1.7,
                            markeredgecolor="black", markeredgewidth=0.6, zorder=3)
            ax_clr.scatter([x] * len(clrs), clrs, s=28, color=colors[prof],
                           alpha=0.45, zorder=2)
    if len(corners) > 1:
        ax_clr.axvline(3.0, color="#999999", linestyle="--", linewidth=1.2, zorder=1)
    lo = ax_clr.get_ylim()[0]
    ax_clr.axhspan(-10, 0.0, color="#ffd9d9", alpha=0.38, zorder=0)
    ax_clr.axhline(0.0, color="black", linewidth=1.2, zorder=4)
    ax_clr.set_xlim(min(xs) - 0.7, max(xs) + 0.7)
    ax_clr.set_ylim(min(lo, -0.8), ax_clr.get_ylim()[1])
    ax_clr.text(0.015, 0.06, t["collision_zone"], transform=ax_clr.transAxes,
                fontsize=8.5, color="#a33", ha="left")
    ax_clr.set_xticks(xs)
    ax_clr.set_xticklabels(labels, fontsize=8.2)
    ax_clr.set_ylabel(t["clr_ylabel"], fontsize=9.5)
    ax_clr.set_title(t["clr_title"], fontsize=11, fontweight="bold", pad=9)
    ax_clr.grid(alpha=0.25, axis="y")
    ax_clr.tick_params(labelsize=9)

    fig.suptitle(t["suptitle"], fontsize=13.5, fontweight="bold", y=0.975)
    if out_path is None:
        out_path = ROOT / "outputs" / "figures" / "main_figure_profiles.png"
    out_path = _Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return out_path


def run_profile_figure(args):
    """CLI: 生成论文主图（上 3 相图 + 下 2 统计）。"""
    import json as _json
    from pathlib import Path as _Path
    lang = getattr(args, "lang", None) or "zh"
    default = ("main_figure_profiles_en.png" if lang == "en" else "main_figure_profiles.png")
    out = _Path(getattr(args, "out", None) or (ROOT / "outputs" / "figures" / default))
    phase_jsons = {
        "normal": ROOT / "results/search_2d/cutin_online_phase.json",
        "cautious": ROOT / "results/search_2d/cutin_online_cautious_phase.json",
        "aggressive": ROOT / "results/search_2d/cutin_online_aggressive_phase.json",
    }
    corner_jsons = [
        {"label": "A (10.0, 7.5)", "path": ROOT / "results/reproducibility/corner_probe_10_7.5.json"},
        {"label": "B (16.0, 4.5)", "path": ROOT / "results/reproducibility/corner_probe_16_4.5.json"},
    ]
    path = plot_profile_discrimination({k: str(v) for k, v in phase_jsons.items()},
                                       corner_jsons, out_path=out, lang=lang)
    print(_json.dumps({"figure": str(path), "lang": lang}, ensure_ascii=False, indent=2))
    return path
