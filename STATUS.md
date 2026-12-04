# STATUS —— 当前状态快照

> 每轮实验后更新。评审方请先读本文件，再读 `docs/rounds/ROUND_NN.md`。
> 最后的 experiment ledger 条目：**L72.1**

---

## 1. 全局指标

| 指标 | 数值 | 来源 |
|---|---|---|
| 判据版本 | `scenario-value-v2.0` | `scenario_evo/value.py` |
| 仿真运行总数 | 606 | `results/coverage_report.json` |
| 去重后 valuable | **68** | 同上（按 `content_hash` 去重） |
| ├ `decision_limited` | 61 | 所需减速度远低于极限，主车没及时反应 |
| └ `self_induced_unavoidable` | 7 | 主车自身超速/跟车过近把自己送入不可避 |
| 覆盖场景族 | **5 / 10** | 本体覆盖率 50% |
| 机制槽位 | 6 / 30 | 10 族 × 3 类缺陷模式 |
| 互异缺陷签名 | 18（备选分箱 20） | 分箱敏感性已验证 |
| Shannon 熵 | 2.6158 nats | 签名分布 |
| Chao1 丰富度 | 27.0 | 外推仍有大量未采样机制 |
| 单元测试 | 252 项通过 | `python -m unittest discover -s tests -q` |

判定分布（606 次）：`not_a_failure` 378 / `valuable` 91（去重后 68）/
`invalid_unphysical` 75 / `unknown_no_onset` 57 / `invalid_unreached_speed` 5。

---

## 2. 场景族覆盖状态

| 场景族 | 交互机制 | 状态 | 备注 |
|---|---|---|---|
| `cut_in` | 邻道车切入自车车道 | ✅ 已产出 valuable | 失败边界随主车档位变化 |
| `pedestrian_cross` | 行人从路侧横穿 | ✅ 已产出 valuable | 22 m 外迈步，主车未响应 |
| `brake_then_merge` | 前车急刹诱导 + 侧车响应式切入 | ✅ 已产出 valuable | 二维相图已验证 |
| `cutin_online` | 远距阻滞 + 侧车切入 | ✅ 已产出 valuable | 边界 `12.500 / 12.562 m` |
| `queue_occupy` | 同道双车排队急刹 + 第三车侵占 | ✅ 已产出 valuable | 边界 `15.438 / 15.500 m` |
| `lead_brake` | 同车道前车制动 | ⬜ 未作为独立族产出 | 被 `brake_then_merge` 吸收 |
| `stopped_vehicle` | 同车道静止障碍车 | ⬜ 未产出 | — |
| `queue_chain` | 同车道双车排队停稳 | ⬜ 未产出 | 只有释放顺序自由度 |
| `platoon_release` | 三车级联制动 | ⬜ 未产出 | 需在线阶段 |
| `cutout_reveal` | 前车闪避暴露静止障碍（鬼探头） | ⚠️ **有实验、0 valuable** | 见下方「已知问题」 |

---

## 3. 已知问题（需要优先解决）

### 3.1 `cutout_reveal` 始终无法产出 valuable

- 现象：`evade_trigger_gap` 在 `[6, 18] m` 扫描，遮挡车按时闪避
  （暴露瞬间自车距障碍车 `13.69 → 25.75 m`，需求减速度仅 `1.08–2.16 m/s²`），
  但 **0 次碰撞**，最小净距 `3.48–5.31 m`。
- 已定位原因：CARLA `BehaviorAgent` 对**同车道**前方静止目标的检测极早
  （`car_following_manager` 在 `TTC < 3 s` 即把目标速度压到 0，
  `emergency_stop` 在 `6 m`  bumper 距离），因此视线一解锁就刹停；
  该算法的盲区集中在**邻道/车道外侧向侵入**，而非同车道 `>12 m` 的静止目标。
- 待决：是否值得继续投入机械标定（如更小的触发间隙、渐进横移），
  还是把 `cutout_reveal` 从「对 BehaviorAgent 有区分度」的族中移除，
  并在论文中如实报告为「该主车策略对本机制不敏感」——这本身也是一个有效结论。

### 3.2 缺陷类别分布偏斜

`decision_limited` 61 : `self_induced_unavoidable` 7，`actuation_limited` 为 0。
`actuation_limited` 需要「需求减速度恰好落在 4.0–8.0 之间」的窄带，
当前搜索轴未专门瞄准该带，属采样问题而非判据问题。

### 3.3 场景族之外的维度尚未展开

当前全部实验固定在单一地图（`Town10HD_Opt`）、单一对手车型（`tesla.model3`）、
单一主车策略（`BehaviorAgent`，三档 behavior × 两种 perception）。
跨地图、跨车型、跨 ADS 的泛化性尚未验证。

---

## 4. 下一步候选（待评审排序）

| 编号 | 事项 | 价值 |
|---|---|---|
| A | 补齐 `stopped_vehicle` / `platoon_release`，把族覆盖推到 7/10 | 直接提升本体覆盖率 |
| B | 针对 `actuation_limited` 窄带设计定向采样轴 | 修复类别偏斜 |
| C | 把 `cutout_reveal` 做一个明确的「主车不敏感」结论并归档 | 避免悬而未决 |
| D | 跨主车策略（cautious / aggressive）跑同一套相图，做策略画像对比 | 论文第 5 节主体 |
| E | 跨地图复验（换一张图重跑关键边界） | 泛化性证据 |

---

## 5. 判据实现位置索引

以下行号经 `grep -n` 实测核对（2026-12-05）：

| 概念 | 函数 | 位置 |
|---|---|---|
| 价值判定主流程 | `evaluate_result` | `scenario_evo/value.py:331` |
| 多车危险起始帧与对手判定 | `_select_multi_onset_and_actor` | `scenario_evo/value.py:274` |
| 投影接近速度 | `projected_closing_speed` | `scenario_evo/value.py:82` |
| 需求减速度 | `required_decel_to_avoid` | `scenario_evo/value.py:158` |
| 可解性（制动 + 转向双路径） | `solvability` / `reference_solvable` | `scenario_evo/value.py:138` / `:169` |
| 双状态合规反事实 | `admissible_solvability` | `scenario_evo/value.py:706` |
| 物理一致性主入口 | `motion_consistency` | `scenario_evo/value.py:565` |
| 真值横向加速度（中值滤波） | `_lateral_accel_from_ground_truth` | `scenario_evo/value.py:523` |
| 缺陷归因 | `classify_defect` | `scenario_evo/value.py:669` |
| 搜索引导（不参与判定） | `search_guidance` | `scenario_evo/value.py:755` |
| 一维搜索 | `Generator.search` | `scenario_evo/generator.py:499` |
| 二维相图搜索 | `Generator.search_2d` | `scenario_evo/generator.py:294` |
| 单点评估（二维用） | `Generator.run_point` | `scenario_evo/generator.py:220` |
| 缺陷卡片与覆盖度 | `generate_reports` | `scenario_evo/report.py:133` |
| CARLA 关键帧拼图 | `build_carla_keyframe_strip` | `scenario_evo/visualize.py:61` |
| 三联诊断图 | `plot_scenario_diagnostics` | `scenario_evo/visualize.py:128` |
| 二维相图出图 | `plot_2d_phase_diagram` | `scenario_evo/visualize.py:267` |
