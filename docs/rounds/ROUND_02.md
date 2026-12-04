# ROUND 02 —— 判据口径修正（回应 GEMINI_REPLY_01）

**日期**：2026-12-05
**对应评审**：[GEMINI_REPLY_01.md](GEMINI_REPLY_01.md)
**结论**：评审指出的 4 个 P0 缺陷**经实测全部成立**，已修正。
修正后 `self_induced_unavoidable` 从 7 降为 **0**，valuable 从 68 降为 **60**。
这是一个更小但**可辩护**的结果集。

---

## 1. 本轮改动

| # | 评审条目 | 改动 | 位置 |
|---|---|---|---|
| A | P0-Q2 实锤2：反事实未传投影接近速度 | `admissible_solvability` 新增 `closing_override` 参数，并贯通 `adm_solvable` 与 `actual_solvable` 两个分支 | `scenario_evo/value.py:793+`、调用处 `:438` |
| B | P0-Q2 实锤1：邻道误判为跟车过近 | 新增车道门控 `opponent_in_ego_lane`；`tailgating` 仅在为 `True` 时成立；未知按 `False`。`evaluate_result` 从 onset 帧的 `lateral_m` / `npc_lateral_m` 判定，阈值 `0.5 × LANE_WIDTH_M`（1.75 m） | `scenario_evo/value.py:430-440`、`LANE_WIDTH_M` 定义 `:49` |
| C | P0-Q1(b)：限速硬编码 | 解析地图 OpenDRIVE 实测限速，`admissible_speed_limit_mps` 由 `7.5` 改为 `17.8816`（40 mph，该图最低挂牌值）；单场景可经 `case["road_speed_limit_mps"]` 覆盖 | `scenario_evo/value.py:36` |
| D | P0-额外发现：报表污染 | 新增 `EXCLUDED_DATASET_DIRS`（演示/回归副本）与 `unattributed` 隔离区；`family=null` 记录不再计入签名/熵/Chao1；注释 27→30 槽位修正 | `scenario_evo/report.py:34`、`:155`、`:253`、`:284` |
| E | P1-额外发现：未检查对手纵向减速度 | 新增 `_longitudinal_decel_from_ground_truth`；包络新增 `opponent_decel_mps2 = 10.0`（与主车参考假设 8.0 区分）；**对行人不适用**（行人被撞加速度是接触冲击而非制动动作） | `scenario_evo/value.py:598`、`:649`、`:44` |
| F | P1-Q6 措辞 | ROUND_01 的"确定性 solver"降级为"固定步长同步模式"并标注不过度承诺 | `docs/rounds/ROUND_01.md:28` |

净改动：`value.py` 5 处、`report.py` 5 处、`tests/test_value.py` 4 处（1 处更新 + 3 条新回归）。
**255 项单测全绿**（原 252 + 3 条新增）。

---

## 2. 实验设置

本轮**新跑 0 次 CARLA 仿真**，全部为离线重算 + 一次只读地图查询：

| 活动 | 预算 | 说明 |
|---|---|---|
| 判据常数敏感性扫描 | 0 次仿真 | 487 个唯一案例离线重算，网格 5×4 |
| 地图挂牌限速解析 | 0 次仿真（1 次只读连接） | `map.to_opendrive()` 解析 108 条道路 |
| 报表重算 | 0 次仿真 | 593 个结果文件（剔除 13 条演示副本） |

---

## 3. 结果

### 3.1 地图限速实测（回答 P0-Q1 的"锚定外部标准"）

`Town10HD_Opt` 的 OpenDRIVE 中有 23 条道路带限速定义，单位是 **mph**：

```
unit 统计: {'mph': 23}     max 分布: {'40': 19, '50': 4}
路线 1（road 13/14/15/16/22）: 40 mph = 17.8816 m/s
路线 2（road 18/19/20/21）  : 50 mph = 22.3520 m/s
```

主车巡航速度 7.0–7.4 m/s，**仅为限速的 1/3 左右**。因此：

> 原来被判定为"超速 7.5 m/s"的 3 个 aggressive 案例，
> 实际是在以 40 mph 道路的 45% 速度行驶，**不构成超速**。

### 3.2 归因修正前后对比

| 指标 | ROUND_01 | **ROUND_02** | 变化 |
|---|---|---|---|
| 参与统计的运行数 | 606 | **593** | −13（剔除演示副本） |
| valuable（去重） | 68 | **60** | −8 |
| ├ `decision_limited` | 61 | **60** | −1 |
| ├ `self_induced_unavoidable` | 7 | **0** | **−7（全部为伪归因）** |
| └ `actuation_limited` | 0 | 0 | — |
| 覆盖场景族 | 5/10 | **5/10** | 不变 |
| 机制槽位 | 6/30 | **5/30** | −1（自致槽位消失） |
| 互异签名 | 18 | **13** | −5（4 个 `?` 伪签名 + 1） |
| Shannon 熵 | 2.6158 | **2.282** | −0.334 |
| Chao1 | 27.0 | **15.25** | −11.75（singleton 虚高被修正） |

新增判定类别：`invalid_unavoidable` 8 例——主车失败但**连完美驾驶员也解不开**，
按定义属无效测试，现在被正确归入此桶而非 valuable。

各族 valuable 数：`cut_in` 30、`queue_occupy` 12、`cutin_online` 9、
`brake_then_merge` 6、`pedestrian_cross` 3。

### 3.3 判据常数敏感性（回答 P0-Q1(b)）

487 个唯一案例离线重算，valuable 数随常数变化：

| `actuation_lag_s` | `decel=6.0` | `7.0` | `8.0` | `9.0` |
|---|---|---|---|---|
| 0.10 | 60 | 62 | 62 | 64 |
| 0.15 | 60 | 60 | 60 | 62 |
| **0.20（基线）** | **60** | **60** | **60** | **60** |
| 0.25 | 60 | 60 | 60 | 60 |
| 0.30 | 60 | 60 | 60 | 60 |

- `decel` 在 6.0–9.0（**±50%**）内，valuable **恒为 60，完全不漂移**。
- 仅当 `actuation_lag_s ≤ 0.15` 时上浮最多 +4（6.7%），方向可解释：滞后越短，需求减速度越低，
  更多场景变"可解"。
- 结论：**选 (c) 论证不敏感成立**，且以 (a) 的实测表作为证据，而非口头声明。

### 3.4 一处必须订正的旧结论：`cutout_reveal`

ROUND_01 曾写"6 次运行 0 碰撞，因为 `BehaviorAgent` 及时刹停"。**该结论错误**，已订正：

| 案例 | verdict | `a_lat` (m/s²) |
|---|---|---|
| `gen_normal_los_evad6` | invalid_unphysical | 3.610 |
| `gen_normal_los_evad9` | invalid_unphysical | 3.328 |
| `gen_normal_los_evad12` | invalid_unphysical | 9.191 |
| `gen_normal_los_evad15` | invalid_unphysical | 10.137 |
| `gen_normal_los_evad18` | invalid_unphysical | 3.661 |
| `gen_normal_los_evad16.5` | invalid_unphysical | 3.195 |

6/6 全部超出 3.0 横向包络，**没有任何一次物理合法的 `cutout_reveal` 实验**。
因此对主车行为不能下任何结论。已完成 §3.4 的订正，写入 `STATUS.md` §3.1。

### 3.5 采纳与未采纳的评审意见

| 条目 | 处置 |
|---|---|
| P0-Q1 常数依据 | **采纳 (b)+(a)+(c)**：地图实测限速 + 敏感性表 + 不敏感结论 |
| P0-Q2 邻道误判 | **采纳**，7 例全部清除 |
| P0-Q2 接近速度口径 | **采纳**，反事实与实际统一用投影速度 |
| P0-Q3 不下调 4.0 阈值 | **采纳**，阈值未动；窄带补点列为待办 |
| P0-Q4 不纳入"对手急刹" | **采纳**，`failure_from_events` 未改动 |
| P0 报表污染 | **采纳**，签名 18→13 |
| P1-Q6 边界 repeat | **未做**（需要 CARLA 预算），列为下一轮第一顺位 |
| P1-Q7 Shannon/Chao1 | **采纳 (c) 并主次调换**：README/STATUS 已将熵与 Chao1 标注为辅助指标 |
| P1 对手纵向减速 | **采纳但调整阈值**：用 10.0 m/s² 而非 8.0，理由见 §3.6 |
| P1 多 seed 基线 | **未做**，列为下一轮 |
| P2-Q8/Q9 措辞与骨架 | **采纳**，已记录为论文写作基线 |

### 3.6 对评审意见的一处技术异议：对手制动包络不该取 8.0

评审建议"对手纵向减速度 ≤ 8.0 m/s²"。实测发现该阈值会把**合法重刹判成超物理**：

- 全库 183 个含制动的运行中，**73 个**落在 `8.0–8.5 m/s²`（`brake=1.0` 全力制动），
  中位数 8.23。
- 把 8.0 当包络，`brake_then_merge` / `queue_occupy` / `cutin_online` 三个族
  **整体被判 invalid**（valuable 一度从 68 掉到 36，覆盖族 5→2）。
- 8.0 是"合格驾驶员能提供多少制动"的**参考假设**，不是"车辆最多能产生多大减速度"的
  **物理上限**。干沥青 `µ≈1.0 → a=µg≈9.8 m/s²`，故取 10.0。

同时：该检查**对行人不适用**。`pedestrian_cross` 有 11 个运行显示 48.5 m/s²，
那是行人被撞后的接触冲击，用车辆制动包络衡量会把每次行人碰撞都判成超物理。

---

## 4. 与上一轮对比

| 维度 | ROUND_01 | ROUND_02 |
|---|---|---|
| 判据缺陷 | 4 处未知 | 4 处已修 |
| 伪归因 | 7 例 | 0 例 |
| 统计污染 | 4 个 `?` 伪签名 | 0 个 |
| 常数依据 | 三个口头假设 | 限速实测 + 敏感性表 |
| 结论强度 | 68 valuable（含 7 例伪） | 60 valuable（全部可辩护） |

---

## 5. 请评审的具体问题

### P0 —— 决定下一轮做什么

**Q1. `self_induced_unavoidable` 归零后，这个分支在论文里怎么定位？**
现状：判据**能**表达该模式（有 3 条单测覆盖），但当前数据集里触发不了，
因为主车巡航速度只有限速的 1/3。
- (a) 保留为判据能力，另**专门构造一个高巡航速度（如 15 m/s）的场景集**来演示该分支；
- (b) 保留但降级为 future work，论文只报告 60 例 `decision_limited`；
- (c) 从判据中移除。
我倾向 (a) 但要额外预算（约 12–18 次仿真）。请判断这是否值得，
以及如果做，巡航速度该取多少才能既触发超速又保证场景本身物理合法。

**Q2. `cutout_reveal` 的闪避轨迹怎么改成物理合法？**
当前 `evade` 用 `lookahead=10 m` 的 PID 转向，实测 `a_lat` 3.19–10.14。
要同时满足"有足够横移量暴露障碍（≥1.75 m）"和"`a_lat ≤ 3.0`"，需要：
更长的横向过渡时间 / 更小的目标偏移 / 分段横向速度规划。
请给出一个具体可实现的方案（横移量、过渡时长、是否需要改 `evade` 动作语义）。

### P1 —— 预算分配

**Q3. 边界 repeat 的预算怎么分？**
候选：`cutin_online 12.500/12.562` 与 `queue_occupy 15.438/15.500` 两侧各 3 次 = 12 次仿真。
是否够？还是应该优先做 `cut_in`（样本最多，30 个 valuable）？

**Q4. 跨策略 2D 相图的格子密度？**
3 档 behavior × `3×3` 网格 = 27 次；`5×5` = 75 次。
论文要证明"不同策略的安全边界偏移"，哪个密度够用？

**Q5. `actuation_limited` 窄带补点该放哪？**
`cut_in` 在 `t=7.5` 是 `a_req=3.939`，`t=8.143` 跳到 `13.354`。
建议在 `[7.5, 8.143]` 之间补 4–6 点，对吗？还是这个跳跃说明存在**不连续跳变**
（主车决策模式切换）而不只是采样稀疏？

### P2 —— 论文

**Q6. Table 1（常数与来源）能否逐条给出可引用出处？**
需要的条目：`actuation_lag_s=0.2`、`decel_mps2=8.0`、`lat_accel_mps2=3.0`、
`COMFORTABLE_DECEL_MPS2=4.0`、`opponent_decel_mps2=10.0`、
`admissible_min_headway_s=1.0`、`LANE_WIDTH_M=3.5`。
请给每条一个具体的标准编号或文献，我需要能写进论文的引用。

**Q7. 修正后的 claim 该怎么重写？**
原 abstract 草稿里"filters out [X]% unphysical/unsolvable runs"现在有了实测值：
593 次中 `invalid_unphysical` 81（13.7%）、`invalid_unavoidable` 8（1.3%）。
但 `self_induced_unavoidable` 分支已空，措辞该如何调整才不夸大？

---

## 6. 执行方备注

- 本轮所有数字均给出可复算路径：`campaign.py report`（报表）、
  `results/sensitivity_criterion_constants.json`（敏感性网格）。
- `docs/rounds/GEMINI_REPLY_01.md` 为评审原文归档。
- 修改前的 `value.py` / `report.py` / `test_value.py` 备份在
  `tmp/gemini_r01/`（未入库，仅本地留痕）。
