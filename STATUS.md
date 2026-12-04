# STATUS —— 当前状态快照

> 每轮实验后更新。评审方请先读本文件，再读 `docs/rounds/ROUND_NN.md`。
> 最后更新：ROUND_02（判据口径修正）。最新 experiment ledger：L72.1。

---

## 0. ROUND_02 修正摘要（本轮已改，指标随之变化）

外部评审指出四个 P0 缺陷，全部经实测复核成立，已修正：

| 编号 | 缺陷 | 修正 | 影响 |
|---|---|---|---|
| A | `admissible_solvability` 未传投影接近速度，退回标量速度相减 | 新增 `closing_override` 并贯通两个分支 | 反事实与事实口径统一 |
| B | `tailgating` 不检查对手是否在自车车道内 | 新增车道门控 `opponent_in_ego_lane`，未知按不成立处理 | **7 例误归因被清除** |
| C | 合规限速硬编码 `7.5 m/s` | 解析地图 OpenDRIVE，改用实测挂牌限速 `17.8816 m/s`（40 mph） | **剩余 3 例也不再是超速** |
| D | 报表混入演示副本与 `family=null` 记录 | 新增 `EXCLUDED_DATASET_DIRS` 与 `unattributed` 隔离 | 签名 18→13，熵 2.6158→2.282 |
| E | 物理一致性未检查对手纵向减速度 | 新增 `opponent_decel_mps2=10.0` 包络（对行人豁免） | 拒绝"一帧瞬停"伪场景 |

**结果：`self_induced_unavoidable` 从 7 降为 0。** 不是判据坏了，而是原来的 7 例全部是
"邻道并排 + 硬编码限速过低"造成的伪归因。当前数据集里主车始终以约 7.4 m/s 行驶，
而地图最低挂牌限速是 17.88 m/s，**主车从未真正超速**。

---

## 1. 全局指标（ROUND_02 修正后）

| 指标 | 数值 | 来源 |
|---|---|---|
| 判据版本 | `scenario-value-v2.0`（ROUND_02 修订） | `scenario_evo/value.py` |
| 仿真运行总数 | 593（剔除 13 条演示副本） | `results/coverage_report.json` |
| 去重后 valuable | **60** | 同上（按 `content_hash` 去重） |
| ├ `decision_limited` | 60 | 所需减速度远低于极限，主车仍未反应 |
| ├ `actuation_limited` | 0 | 见 §3.2 |
| └ `self_induced_unavoidable` | **0** | 见 §0：原 7 例均为伪归因 |
| 覆盖场景族 | 5 / 10 | 本体覆盖率 50% |
| 机制槽位 | 5 / 30（16.7%） | 10 族 × 3 类缺陷模式 |
| 互异缺陷签名 | 13（备选分箱 15） | 分箱敏感性已验证 |
| Shannon 熵 | 2.282 nats | 签名分布（辅助指标） |
| Chao1 丰富度 | 15.25 | 外推下界（辅助指标） |
| 单元测试 | 255 项通过 | `python -m unittest discover -s tests -q` |

判定分布（593 次）：`not_a_failure` 373 / `valuable` 69（去重 60）/
`invalid_unphysical` 81 / `unknown_no_onset` 57 / `invalid_unavoidable` 8 /
`invalid_unreached_speed` 5。

各族 valuable 数：`cut_in` 30、`queue_occupy` 12、`cutin_online` 9、
`brake_then_merge` 6、`pedestrian_cross` 3。

---

## 2. 场景族覆盖状态

| 场景族 | 交互机制 | valuable | 状态 |
|---|---|---|---|
| `cut_in` | 邻道车切入自车车道 | 30 | ✅ |
| `queue_occupy` | 同道双车排队急刹 + 第三车侵占 | 12 | ✅ |
| `cutin_online` | 远距阻滞 + 侧车切入 | 9 | ✅ |
| `brake_then_merge` | 前车急刹诱导 + 侧车响应式切入 | 6 | ✅ |
| `pedestrian_cross` | 行人从路侧横穿 | 3 | ✅ |
| `lead_brake` | 同车道前车制动 | — | ⬜ 被 `brake_then_merge` 吸收 |
| `stopped_vehicle` | 同车道静止障碍车 | — | ⬜ 未产出 |
| `queue_chain` | 同车道双车排队停稳 | — | ⬜ 未产出 |
| `platoon_release` | 三车级联制动 | — | ⬜ 未产出 |
| `cutout_reveal` | 前车闪避暴露静止障碍（鬼探头） | 0 | ⚠️ 见 §3.1 |

---

## 3. 已知问题

### 3.1 `cutout_reveal`：**尚无一次物理合法实验**（上一版结论已订正）

ROUND_01 曾写"6 次运行 0 碰撞，因为 BehaviorAgent 刹停了"。**该结论错误**：
那 6 次运行的 `a_lat` 分别为 `3.610 / 3.328 / 9.191 / 10.137 / 3.661 / 3.195 m/s²`，
**全部超过 3.0 红线，全部是 `invalid_unphysical`**。遮挡车闪避动作本身超物理，
因此对主车行为**不能下任何结论**。

待办：先修遮挡车闪避轨迹使其 `a_lat ≤ 3.0`（合法），在合法前提下重跑一组约 6 次；
若合法后仍 0 碰撞，才可归档为"该主车对本机制不敏感"。

### 3.2 `actuation_limited` 仍为 0

`bench_cutin_guided.json` 在 `t=7.5` 已达 `a_req = 3.939 m/s²`，下一采样点在
`t=8.143` 跳到 `13.354 m/s²`，中间 `[7.5, 8.0]` 未加密，窄带可能被跳过。
待办：在 `cut_in` 的 `[7.5, 8.0]` 补 4–6 点验证。
**不通过下调 4.0 m/s² 阈值来制造样本。**

### 3.3 判据常数敏感性（已完成，结论稳健）

离线重算 487 个唯一案例（0 次 CARLA）：

| `actuation_lag_s` | `decel=6.0` | `7.0` | `8.0` | `9.0` |
|---|---|---|---|---|
| 0.10 | 60 | 62 | 62 | 64 |
| 0.15 | 60 | 60 | 60 | 62 |
| **0.20（基线）** | **60** | **60** | **60** | **60** |
| 0.25 | 60 | 60 | 60 | 60 |
| 0.30 | 60 | 60 | 60 | 60 |

`decel` 在 6.0–9.0（±50%）区间内 valuable 恒为 60，完全不漂移。

### 3.4 剩余局限

单一地图（`Town10HD_Opt`）、单一对手车型（`tesla.model3`）、单一主车架构
（`BehaviorAgent` 三档 × 两种 perception）。跨地图/跨车型/跨 ADS 泛化性未验证。

---

## 4. 下一步候选（按评审建议排序）

| 编号 | 事项 | 状态 |
|---|---|---|
| D | 跨 `cautious`/`normal`/`aggressive` 跑同一套 2D 相图 | **第一顺位**（论文最具区分度证据） |
| F | 边界 repeat 稳定性（边界两侧各 3 次）+ 多 seed random 基线 | 第二顺位 |
| C | `cutout_reveal` 物理合法化后复验并归档 | 第三顺位 |
| A | 补 `stopped_vehicle` / `platoon_release` 到 7/10 | 第四顺位 |
| E | 换地图复验关键边界 | 第四顺位 |

---

## 5. 判据实现位置索引

以下行号经 `grep -n` 实测核对（ROUND_02）：

| 概念 | 函数 | 位置 |
|---|---|---|
| 价值判定主流程 | `evaluate_result` | `scenario_evo/value.py:331` |
| 多车危险起始帧与对手判定 | `_select_multi_onset_and_actor` | `scenario_evo/value.py:274` |
| 投影接近速度 | `projected_closing_speed` | `scenario_evo/value.py:82` |
| 需求减速度 | `required_decel_to_avoid` | `scenario_evo/value.py:158` |
| 可解性（制动 + 转向） | `solvability` / `reference_solvable` | `scenario_evo/value.py:138` / `:169` |
| 双状态合规反事实 | `admissible_solvability` | `scenario_evo/value.py`（含车道门控） |
| 物理一致性入口 | `motion_consistency` | `scenario_evo/value.py` |
| 真值横向加速度 | `_lateral_accel_from_ground_truth` | `scenario_evo/value.py:523` |
| 真值纵向减速度 | `_longitudinal_decel_from_ground_truth` | `scenario_evo/value.py`（ROUND_02 新增） |
| 缺陷归因 | `classify_defect` | `scenario_evo/value.py:669` |
| 搜索引导（不参与判定） | `search_guidance` | `scenario_evo/value.py:755` |
| 一维搜索 | `Generator.search` | `scenario_evo/generator.py:499` |
| 二维相图搜索 | `Generator.search_2d` | `scenario_evo/generator.py:294` |
| 缺陷卡片与覆盖度 | `generate_reports` | `scenario_evo/report.py:133` |
| 演图：关键帧/诊断/相图 | `build_carla_keyframe_strip` / `plot_scenario_diagnostics` / `plot_2d_phase_diagram` | `scenario_evo/visualize.py:61` / `:128` / `:267` |
