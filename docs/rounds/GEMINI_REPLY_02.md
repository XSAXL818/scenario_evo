# GEMINI_REPLY_02 —— 对 ROUND_02 的评审意见（原文归档）

> 由协调者从外部评审对话框转交。执行方按此逐条复核。
> 结论优先段与问题清单保持原意，格式按 REVIEW_PROTOCOL §5 要求。

## 结论优先

Round 02 的 4 项 P0 修正与离线敏感性验证非常扎实（`self_induced_unavoidable` 清零与
`opponent_decel_mps2 = 10.0` 的实证纠偏都站得住），但核对新版 `scenario_evo/value.py`
时发现**本轮改动在 `admissible_solvability` 引入了 2 处新边界 bug（必须先补修）**；
下一步策略上，**不建议**为演示 `self_induced_unavoidable` 硬造高速场景集，应把 CARLA
预算集中在「`cutout_reveal` 余弦平滑合法化 → 跨策略 2D 相图（`cautious/aggressive` 各 14 次）
→ 关键边界 repeat 与 `cut_in` 窄带补点」。

---

## [P0] 判据新发现 bug + Q1/Q2 决策

### [P0-新发现A] `admissible_solvability` 中 `g_adm` 漏了 `lane_ok` 门控

位置：`value.py:820`、`830`。第 820 行无条件 `g_adm = max(float(gap_m), v_adm * t_min)`，
第 830 行才定义 `lane_ok`。若出现"邻道切入 + 主车超速"（`speeding=True, lane_ok=False`），
`g_adm` 仍会被放大到 `v_adm * t_min`，把本不该享有的同车道跟车间距送给邻道反事实。

改法：`lane_ok` 提到 820 行之前，并改为
`g_adm = max(float(gap_m), v_adm * t_min) if lane_ok else float(gap_m)`。

### [P0-新发现B] 实际 `closing_override` 原样传入合规分支，导致"纯超速"无法触发

位置：`value.py:822-823`（联动 `:161-162`）。`required_decel_to_avoid` 在
`closing_override is not None` 时完全忽略 `v_adm`，于是在邻道纯超速场景下
`adm_req` 与 `actual_req` 完全相等，永远判不出 `self_induced_unavoidable`。

改法：调用前按速度差修正
`adm_closing = max(0.0, closing_override - (ego_speed_mps - v_adm))`，
只把 `adm_closing` 传给合规分支；`actual_solvable` 仍用原 `closing_override`。
并补 1 条"邻道超速 + 非空 `closing_override`"回归单测。

### [P0-Q1] `self_induced_unavoidable` 归零后的论文定位 → 选 (b)

不选 (a)：`Town10HD_Opt` 最低挂牌限速 `17.88 m/s`（40 mph），`15 m/s` 仍未超速；
触发超速需 `> 18.1 m/s`，短直道城市地图上强拉高速易破坏预热与路口稳定性。

论文定位：Method 保留"双状态合规反事实"作为判据理论完备性（附单测），
Results 正面呈现归零——"修正前 7 例伪归因，修正后归零，证明严格物理与法规门控
消除了假阳性；城市低速巡航下 `BehaviorAgent` 的真实缺陷 100% 集中于
`decision_limited`"。该分支留作高速/激进跟车 ADS 的 future work。

### [P0-Q2] `cutout_reveal` 闪避轨迹物理合法化方案

不改 `evade` 外层语义，单帧阶跃改为余弦 S 型 + 增大前视：

1. 目标横移量保持 `offset_m = 3.5 m`；
2. 余弦平滑斜坡（复刻行人写法）：
   `offset(t) = (offset_m/2)·(1 − cos(π·min(1, (t−t0)/T)))`，
   过渡时长 `T = 2.8–3.0 s`（理论峰值横向加速度 `π²Δy/(2T²)` = 2.20 / 1.92 m/s²）；
3. `is_evade` 分支 `lookahead` 由 `10.0` 提到 `14.0`（或 `max(12.0, 2.0·speed)`），
   并对 `control.steer` 限幅 `[-0.35, 0.35]`；
4. `evade_trigger_gap` 由 `[6,18]` 调整为 `[12,22]`，避免过近触发导致遮挡车撞障碍。

注：`a_lat ≤ 3.0` 为运动学理论推测，需执行方在 CARLA 中跑 5–6 次实测确认；
若物理合法后仍 0 碰撞，即可正式归档为"主车对该机制不敏感"。

### [确认 §3.6 技术异议]

同意 `opponent_decel_mps2 = 10.0 m/s²`（区分主车参考假设 8.0 与干沥青附着
物理极限 µg ≈ 9.81），并同意对行人豁免纵向制动检查。

---

## [P1] 实验预算分配

### [P1-Q3] 边界 repeat：18 次（完整）或 12 次（精简，必须含 `cut_in`）

`cut_in` 占全部 valuable 的一半（30/60），且 ROUND_01 已观察到
`bench_cutin_guided` 与 `policy_normal` 在 `t=7.5 / 9.0` 结果差异，审稿人必查。
建议：`cut_in` 左边界（6.750/6.938）+ `cutin_online`（12.500/12.562）+
`queue_occupy`（15.438/15.500）各 6 次 = 18 次。

### [P1-Q4] 跨策略 2D 相图：复用 `budget = 14`，只补 `cautious` 与 `aggressive`（28 次）

纯 `3×3`（9 点）边界太粗；`5×5`（75 次）浪费在安全区内部。
只需对同一场景族补跑两档，共 28 次即可输出三档等预算对比相图。

### [P1-Q5] `actuation_limited` 窄带补点：`cut_in` 的 `[7.50, 8.10]` 补 5 点

（推测，需实测）`3.939 → 13.354 m/s²` 的陡升大概率是 `a_req = v_c²/(2(gap − 0.2v_c))`
在有效净空趋近 0 时的双曲奇异性（`t=7.5` 时 usable = 2.29 m，`t=8.143` 时 0.61 m），
而非主车决策跳变。

---

## [P2] 论文写作

### [P2-Q6] Table 1 常数与可引用出处（建议，投稿前需核对年份与条款号）

| 参数 | 取值 | 出处 |
|---|---|---|
| `actuation_lag_s` | 0.2 s | ISO 15622:2018；Shalev-Shwartz et al. (2017) RSS (arXiv:1708.06374)；液压建压延迟 0.15–0.30 s |
| `decel_mps2` | 8.0 m/s² | Euro NCAP / NHTSA AEB 协议（~0.8 g） |
| `lat_accel_mps2` | 3.0 m/s² | ISO 11270:2014（LKAS 横向上限）；ISO 21202:2020（PALS） |
| `COMFORTABLE_DECEL_MPS2` | 4.0 m/s² | ISO 15622:2018（ACC 自动减速上限）；AASHTO Green Book；RSS `a_min,brake` |
| `opponent_decel_mps2` | 10.0 m/s² | 干沥青 µg ≈ 9.81（µ≈1.0）；Gillespie (1992) / Wong (2008) |
| `admissible_min_headway_s` | 1.0 s | ISO 15622:2018；UN R157 (ALKS) |
| `LANE_WIDTH_M` | 3.5 m | AASHTO Green Book（3.0–3.6 m）+ `Town10HD_Opt` OpenDRIVE 实测 |

### [P2-Q7] 修正后的 Abstract 措辞

> We present a physics-grounded scenario evaluation and boundary-discovery framework
> that isolates algorithm-attributable ADS failures from kinematically inconsistent or
> physically unavoidable runs via dual-branch (braking and steering) solvability,
> vehicle-envelope verification, and a lane-gated compliance counterfactual. Across
> 593 CARLA simulations spanning five interactive urban scenario families, our criterion
> filters out 15.0% invalid runs (13.7% unphysical, 1.3% unavoidable) and identifies
> 60 deduplicated decision-limited failures whose counts remain invariant under ±50%
> braking-limit perturbations. Combined with strictly isolated 1D/2D adaptive search,
> the framework maps distinct safety-boundary shifts across ADS behavior profiles under
> tight simulation budgets.

收口要点：用实测值落地 invalid 占比；只宣称 60 个 `decision_limited`；
`lane-gated compliance counterfactual` 作为方法能力提及而不宣称在当前数据集触发；
把敏感性表写成 Abstract 亮点。

---

## 不要做的

1. 不要为演示 `self_induced_unavoidable` 在 `Town10HD_Opt` 上硬造 15/20 m/s 高速场景集。
2. 不要在修复 `value.py:820` 与 `:822-823` 两处新 bug 之前冻结判据版本。
3. 不要跑 `5×5`（75 次）满网格跨策略相图，用 `budget=14` 补两档（28 次）。
4. 不要跳过 `cut_in` 只对 `cutin_online / queue_occupy` 做边界 repeat。
