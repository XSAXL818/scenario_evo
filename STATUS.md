# STATUS —— 当前状态快照

> 每轮实验后更新。评审方请先读本文件，再读 `docs/rounds/ROUND_NN.md`。
> 最后更新：ROUND_11（**P2-M1 SUT 抽象落地**；282 项单测通过；两次冒烟验证闭环修复与限速突破）。最新 ledger：L77.1。

---

## 0. 三轮修正轨迹（指标一路收紧，结论一路变硬）

| 轮次 | 触发原因 | valuable | 关键变化 |
|---|---|---|---|
| ROUND_01 | 建立基线 | 68 | — |
| ROUND_02 | 评审指出 4 处 P0 | 60 | 邻道误判清零、限速改用地图实测、报表去污 |
| ROUND_03 | 评审指出 2 处新 bug + 自查 | 48 | 补修 2 处判据 bug、排除无效运行、只统计正式目录 |
| ROUND_04 | 修运行器 + 确定性排查 + 格点统计 | 48 | `cut_in` 锚定修复、子步锁排除、离线回放交叉验证 97.8% |
| ROUND_05 | 按评审规格收尾 | **48（冻结）** | 回放口径微修、互补格点、主图、引用分级 |
| ROUND_06 | 主图重排 + 起草第 3/6 节 | 48（冻结） | 上3下2满铺、中英双版、嵌套失败集合发现、敏感性口径重算 |
| ROUND_07 | 执行 5 条裁决 | 48（冻结） | 集合措辞勘误、not-executed 拆解、空类交代、图内标题同步共享格点 |
| ROUND_08 | 落盘第 4/5/7 节 + 核对 | 48（冻结） | SECTION_04/05/07 入库、SECTION_06 四处笔误清理、26 项核对通过、4 处差异待裁决 |
| ROUND_09 | 执行裁决 (i) | 48（冻结） | §7.3 加注 cut_in_fast 不在 v1 冻结数据 |
| ROUND_10 | v1 全稿收口 | 48（冻结） | B1–B4 改正文对齐实现；Abstract/S1/S2 落盘；28 处交叉引用与关键数字终检通过 |
| **ROUND_11** | P2-M1 SUT 抽象 | 48（冻结） | 新增 sut.py（4 适配器）+ 25 单测；suite_runtime 4 处挂载点解耦；冒烟：LatAware 消解 Corner B 碰撞(净距+6.11m)、Speeding 实测 89.7 km/h 越限 |

> 数字变小不是退步：每一次下降都对应一个被消除的假阳性或口径污染。
> **48 是目前唯一可以逐条辩护的数字。**

---

## 0.5 数据冻结（ROUND_05）

主实验数据已冻结，以下数字进入论文，不再变动：

| 项 | 值 |
|---|---|
| 正式运行 / valuable | 231 / **48**（全部 `decision_limited`） |
| 覆盖族 / 机制槽位 | 5/10 / 5/30 |
| 签名 / Shannon / Chao1 | 11（备选 14）/ 2.1172 / 13.25 |
| 回放交叉验证 | 134/137 = 97.8%，48/48 |
| 格点统计 | 2 点 × 3 档 × N=5，Fisher `p = 0.0079` |
| 主图 | `figures/main_figure_profiles.png`（中）/ `..._en.png`（英） |
| 论文 | **v1 全稿 8 文件齐备**（Abstract + Sections 1–7），见 `docs/paper/` |

后续若需追加 Case Study，需显式解冻并记录在 ROUND 文档中。

---

## 1. 全局指标（ROUND_03 正式口径）

口径定义：只扫描正式实验目录（`bench_cutin*` / `generated_*` / `search_*` / `bisect_cutout`），
且只计入运行器判定 `valid=True` 的结果。

| 指标 | 数值 | 来源 |
|---|---|---|
| 判据版本 | `scenario-value-v2.0`（ROUND_03 修订） | `scenario_evo/value.py` |
| 扫描运行数 | 231 | `results/coverage_report.json` |
| 去重后 valuable | **48** | 同上 |
| ├ `decision_limited` | 48 | 需求减速度远低于极限，主车仍未反应 |
| ├ `actuation_limited` | 0 | 见 §3.3（是口径结论，非采样不足） |
| └ `self_induced_unavoidable` | 0 | 见 §3.5（原 7 例为伪归因） |
| 覆盖场景族 | 5 / 10 | 本体覆盖率 50% |
| 机制槽位 | 5 / 30（16.7%） | 10 族 × 3 类缺陷模式 |
| 互异缺陷签名 | 11（备选分箱 14） | 分箱敏感性已验证 |
| Shannon 熵 | 2.1172 nats | 辅助指标 |
| Chao1 丰富度 | 13.25 | 辅助指标 |
| 单元测试 | 257 项通过 | `python -m unittest discover -s tests -q` |

判定分布（231 次）：`not_a_failure` 64 / `valuable` 48 /
**`invalid_run_not_executed` 93** / `invalid_unphysical` 24 / `invalid_unavoidable` 2。

---

## 2. 场景族覆盖状态

| 场景族 | 机制 | valuable | 状态 |
|---|---|---|---|
| `cut_in` | 邻道车切入自车车道 | 多数样本 | ✅ |
| `queue_occupy` | 同道双车排队急刹 + 第三车侵占 | — | ✅ |
| `cutin_online` | 远距阻滞 + 侧车切入 | — | ✅（含三档策略相图） |
| `brake_then_merge` | 前车急刹诱导 + 侧车响应式切入 | — | ✅ |
| `pedestrian_cross` | 行人横穿 | — | ✅ |
| `lead_brake` | 同车道前车制动 | — | ⬜ 被 `brake_then_merge` 吸收 |
| `stopped_vehicle` / `queue_chain` / `platoon_release` | — | — | ⬜ 未产出 |
| `cutout_reveal` | 前车闪避暴露静止障碍 | 0 | ⚠️ 已得**机制级阴性结论**，见 §3.1 |

---

## 3. 已知问题

### 3.1 `cutout_reveal`：危险与物理合法互斥（阴性结论已确立）

余弦 S 型斜坡（`EVADE_RAMP_DURATION_S = 2.8`、`lookahead = 14`、`steer ≤ 0.35`）
使闪避本身合法（斜坡期间 `a_lat` 仅 0.1–1.2 m/s²），但暴露了真正的约束：

| `evade_trigger_gap` | verdict | `a_lat` | 暴露时自车距障碍 |
|---|---|---|---|
| 27.0 m | `invalid_unphysical` | 10.165 | 34.5 m |
| **27.7 m** | `not_a_failure` | **1.160** | 35.2 m |
| 28.0 m | `not_a_failure` | 0.987 | 35.9 m |

遮挡车让出车道（横移 ≥ 2.65 m）实测需约 **28 m** 行程（转向 PID 跟踪滞后远大于余弦理论值）。
物理合法的最早触发是 **27.7 m**，此时自车仍有 35 m 余量、`a_req ≤ 0.74 m/s²`，
`BehaviorAgent` 必然通过。

> **结论**：该机制对本 ADS 不可判别——不是"主车不敏感"，
> 而是"要危险就必须物理非法，要物理合法就必然安全"。

### 3.2 ⚠️ 运行间非确定性（最严重，影响论文核心宣称）

同一 case（`gen_normal_t9`，配方与出生点完全一致）复跑 5 次：

| 运行 | 碰撞 | 最小净距 | NPC 横移终值 |
|---|---|---|---|
| 归档（旧版运行器） | 是 | 0.193 m | 2.281 m |
| 复跑 1–5 | **否（5/5）** | 0.437–0.627 m | 1.689–1.880 m |

**已撤回的宣称**：ROUND_01/02 的"边界分辨率 `0.062 m`"不成立。

ROUND_04 已排查处置：锁定物理子步（`0.01 s × 10`）后净距极差 `0.0582 → 0.0744 m`，
**没有改善**，说明漂移不是子步设置造成的。
→ 正式口径采用**过渡带 + N=5 翻转率**，不再宣称逐次可复现。
证据：`results/reproducibility/substepping_test.json`、`repeat_flip_t9.json`。
附带：`cautious` 档在远离接触时 5 次结果完全相同，说明稳定区间复现性良好。

### 3.3 `actuation_limited = 0` 是口径结论，不是采样不足

`cut_in` 在 `trigger_at_s ∈ [7.60, 8.00]` 补 6 点，全部 `not_a_failure`：
`a_req` 高达 49–68 m/s²（远超 8.0），但主车净距 1.22–1.33 m、无碰撞。
该区间的高 `a_req` 来自 onset 瞬间"对手仍在邻道、净空极小"的投影；
实际对抗中对手继续前进、接近速度迅速下降，主车得以避开。
因此该族的 `a_req` 分布**不落在 4.0–8.0 窄带**，补点无法产生 `actuation_limited` 样本。

### 3.4 正式运行里 40% 未按设计执行（`valid=False`）

231 次正式运行中 93 次 `valid=False`，主因是 `cut_in` 的切入车未进入自车车道
（`cut_in_entered_lane=False`）就结束。判据侧已排除这些运行，但根因在运行器，
待决策处置方式（见 ROUND_03 §5 Q1）。

### 3.5 判据常数敏感性（稳健）

487 案例离线重算：`decel ∈ [6.0, 9.0]`（±50%）时 valuable **恒为 60**（ROUND_02 口径），
不漂移；仅 `actuation_lag_s ≤ 0.15` 时上浮 ≤ 4 例。
证据：`results/sensitivity_criterion_constants.json`。

### 3.6 剩余局限

单一地图（`Town10HD_Opt`）、单一对手车型（`tesla.model3`）、单一主车架构
（`BehaviorAgent` 三档 × 两种 perception）。跨地图/车型/ADS 泛化性未验证。

---

## 3.7 P2-M1 后的新能力（ROUND_11）

| 能力 | 状态 |
|---|---|
| SUT 抽象层 `scenario_evo/sut.py` | ✅ `SUTAdapter` + 4 适配器，默认与 v1 逐字节等价 |
| 多 SUT 运行时切换 | ✅ `campaign.py search --sut <name> --sut-kwargs '<json>'` |
| 闭环修复层 `LatAwareBehaviorAgent` | ✅ 冒烟：Corner B 由 5/5 碰撞 → 0 碰撞、净距 +6.114 m |
| 超限速 SUT `SpeedingBehaviorAgent` | ✅ 冒烟：实测 24.911 m/s（89.7 km/h）> 40 mph 限速 |
| `self_induced_unavoidable` 可触发性 | ⏳ 尚未跑批量搜索验证 |

---

## 4. 下一步候选

| 编号 | 事项 | 状态 |
|---|---|---|
| G | 解决非确定性：复现率 → 边界可报 | **第一顺位**（影响核心宣称） |
| H | 修 `cut_in` 事件未执行（93/231） | 第二顺位 |
| I | `(10.0, 7.5)` 判别性格点加密，确认非翻转噪声 | 第三顺位 |
| J | `cut_in` / `cutin_online` / `queue_occupy` 边界 repeat（18 次） | 随 G 一起做 |
| A | 补 `stopped_vehicle` / `platoon_release` | 第四顺位 |
| E | 换地图复验 | 第四顺位 |

---

## 5. 判据实现位置索引

| 概念 | 函数 | 位置 |
|---|---|---|
| 价值判定主流程 | `evaluate_result` | `scenario_evo/value.py:331` |
| 多车危险起始帧与对手判定 | `_select_multi_onset_and_actor` | `value.py:274` |
| 投影接近速度 | `projected_closing_speed` | `value.py:82` |
| 需求减速度 | `required_decel_to_avoid` | `value.py:158` |
| 可解性（制动 + 转向） | `solvability` / `reference_solvable` | `value.py:138` / `:169` |
| 双状态合规反事实（含车道门控与速度差修正） | `admissible_solvability` | `value.py` |
| 物理一致性入口 | `motion_consistency` | `value.py` |
| 真值横向 / 纵向加速度 | `_lateral_accel_from_ground_truth` / `_longitudinal_decel_from_ground_truth` | `value.py` |
| 缺陷归因 | `classify_defect` | `value.py:669` |
| 搜索引导（不参与判定） | `search_guidance` | `value.py` |
| 一维 / 二维搜索 | `Generator.search` / `Generator.search_2d` | `generator.py` |
| 缺陷卡片与覆盖度（含 valid 与正式目录过滤） | `generate_reports` | `report.py` |
| 出图 | `build_carla_keyframe_strip` / `plot_scenario_diagnostics` / `plot_2d_phase_diagram` | `visualize.py` |
