# ROUND 05 —— 按评审规格收尾：回放口径微修、互补格点、主图、引用分级

**日期**：2026-12-05
**对应评审**：[GEMINI_REPLY_04.md](GEMINI_REPLY_04.md)
**状态**：主实验数据**到此冻结**，转入论文撰稿。

---

## 1. 本轮改动（全部按评审规格，无自主设计）

| # | 评审条目 | 落法 | 位置 |
|---|---|---|---|
| A | [P0-Q1] `cut_in` 单位：选 (b)，不修物理、不加 `cut_in_fast` | 增加单位注释；新增 `CUT_IN_VALID_TRIGGER_MAX_S = 5.0`；搜索入口超界时告警（不改数据） | `suite_runtime.py:19-24`、`:997-1002`；`generator.py` |
| B | [P0-代码核对] `rollout.py` 读全局净距而非目标对手 | 新增 `_hazard_gap(row, hazard)`，优先取 `actors[hazard].clearance_proxy_m`，缺省回退全局 | `rollout.py:31-45` |
| C | [P0-代码核对] 术语精确化 | 模块级注明这是 **1D longitudinal counterfactual braking rollout**，非 2D 包围盒回放 | `rollout.py:12-15` |
| D | [P1-Q3] 补跑 `(16.0, 4.5)` 三档 × N=5 | 15 次 CARLA 仿真 | `results/reproducibility/corner_probe_16_4.5.json` |
| E | [P1-Q3] 主图 | 新增 `plot_profile_discrimination` + `campaign.py profile-figure` | `visualize.py`；`figures/main_figure_profiles.png` |
| F | [P2-Q4] Table 1 分级引用 | 注释分级 `[一手]` / `[弱引]`，与论文 Table 1 对应 | `value.py:20-52`、`:666+` |

单测 257 项全绿。

---

## 2. 实验设置

| 批次 | 运行数 | 用途 |
|---|---|---|
| `(16.0, 4.5)` 三档 × N=5 | **15** | 与 `(10.0, 7.5)` 配对做双向交叉印证 |
| `rollout-check` 重跑 | 0 CARLA | 验证净距口径微修后结论不变 |
| **CARLA 合计** | **15** | — |

---

## 3. 结果

### 3.1 回放微修：数值变了，结论没变（评审预判正确）

`rollout.py` 此前读全局 `clearance_proxy_m`（对全部背景车取 min），多车族里可能取到
非碰撞对手。改为优先取 `actors[hazard]` 后：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 逐条净距数值变化 | — | **22 / 137 条**（最大由 `+7.40` 变为 `+43.31`） |
| 判定翻转 | — | **0 条** |
| 与闭式判据一致率 | 134/137 = 97.8% | **134/137 = 97.8%** |
| valuable 中被回放确认可解 | 48/48 | **48/48** |

22 条变化集中在 `cutout_reveal`：旧实现取到的是遮挡车净距（≈7 m），
应为静止障碍车净距（≈43 m）。**口径确实错了，但因为两侧都判可解，结论不受影响。**

### 3.2 互补格点 `(16.0, 4.5)`：双向印证成立

| 格点 | `cautious` | `normal` | `aggressive` |
|---|---|---|---|
| **A** `(10.0, 7.5)` | 0/5 | 0/5 | **5/5** |
| **B** `(16.0, 4.5)` | **0/5** | 5/5 | 5/5 |

- A 点：只有 `aggressive` 失败 → **激进劣于常规**
- B 点：只有 `cautious` 通过 → **谨慎优于常规**
- 合起来：`cautious > normal > aggressive` 的单调排序成立

Fisher 精确检验（双侧）：

| 比较 | 表 | `p` |
|---|---|---|
| A: cautious vs aggressive | 0/5 vs 5/5 | **0.0079** |
| A: normal vs aggressive | 0/5 vs 5/5 | **0.0079** |
| B: cautious vs normal | 0/5 vs 5/5 | **0.0079** |
| B: cautious vs aggressive | 0/5 vs 5/5 | **0.0079** |
| A: cautious vs normal | 0/5 vs 0/5 | 1.00（无差异，符合预期） |
| B: normal vs aggressive | 5/5 vs 5/5 | 1.00（无差异，符合预期） |

零差异的两组 p 值 = 1，恰好说明检验没有假阳性——差异只出现在真实差异处。

`sdc` 细节：B 点 `cautious` 五次净距 `1.674 / 1.674 / 1.677 / 1.674 / 1.674`（极差 3 mm），
`normal` 为 `−0.597 … −0.476`（极差 0.121 m），再次印证漂移只在接触临界带被放大。

### 3.3 主图

`figures/main_figure_profiles.png`（2358×1464）：

- 上排：三档 2D 相图，A/B 两格点用空心圈标出，标题标注各族 `valuable k/n`
- 右上：两个格点的碰撞率柱图 + Fisher `p` 值文本框
- 下排：两格点 × 三档的最小净距散点 + 均值±标准差误差棒，零线标出接触阈值

数据源：`results/search_2d/cutin_online_{cautious,normal,aggressive}_phase.json` +
`results/reproducibility/corner_probe_{10_7.5,16_4.5}.json`。

### 3.4 `cut_in` 单位与搜索区间

- `params["npc_speed"]` 沿 v1 语义直接送入按 km/h 解释的 PID：`12.6` 即 **12.6 km/h = 3.5 m/s**。
- 新增 `CUT_IN_VALID_TRIGGER_MAX_S = 5.0`；`campaign.py search` 在 `--hi > 5.0` 时打印告警
  （不静默钳制，避免改写数据）。
- 论文 Experimental Setup 需写明：该族为「邻道慢车（3.5 m/s）汇入、主车（7.2 m/s）接近」，
  与 `cutin_online` 的 4.5–7.5 m/s 中速切入互补，不新增 `cut_in_fast`。

### 3.5 Table 1 分级引用已落到代码

| 常量 | 分级 | 出处 |
|---|---|---|
| `admissible_speed_limit_mps = 17.8816` | 一手 | 地图 OpenDRIVE 实测（40 mph 最低档） |
| `LANE_WIDTH_M = 3.5` | 一手 | 同源 OpenDRIVE 实测几何 |
| `opponent_decel_mps2 = 10.0` | 一手 | µg ≈ 9.81；Gillespie (1992) / Wong (2008) |
| `actuation_lag_s = 0.2` | 一手 | Shalev-Shwartz et al. (2017) arXiv:1708.06374 |
| `COMFORTABLE_DECEL_MPS2 = 4.0` | 一手 | 同上（RSS `a_min,brake`）+ ISO 15622 带 |
| `decel_mps2 = 8.0` | 弱引 | "typical operational/test range referenced in ISO 15622 / ISO 11270 / Euro NCAP AEB protocols" |
| `lat_accel_mps2 = 3.0` | 弱引 | 同上 |
| `admissible_min_headway_s = 1.0` | 弱引 | 同上（+ UN R157 量级） |

弱引项统一由 `results/sensitivity_criterion_constants.json` 的 ±50% 敏感性表兜底。

---

## 4. 与上一轮对比

| 维度 | ROUND_04 | ROUND_05 |
|---|---|---|
| 回放口径 | 读全局净距（错） | **按对手取净距**（22 条数值变化，0 条判定变化） |
| 策略排序证据 | 单格点（易被质疑挑点） | **双互补格点 + 6 组 Fisher** |
| 主图 | 无 | **`figures/main_figure_profiles.png`** |
| Table 1 | 待落地 | **注释已分级落到 `value.py`** |
| `cut_in` 语义 | 单位未说明 | **注释 + 搜索上界 + 论文交代要点** |

---

## 5. 数据冻结声明与移交

按评审要求，**主实验数据到此冻结**：

| 冻结内容 | 数值 |
|---|---|
| 正式运行数 | 231 |
| 去重 valuable | 48（全部 `decision_limited`） |
| 覆盖场景族 | 5 / 10 |
| 机制槽位 | 5 / 30 |
| 互异签名 | 11（备选 14） |
| Shannon / Chao1 | 2.1172 / 13.25 |
| 回放交叉验证 | 134/137 = 97.8%，48/48 |
| 格点统计 | 2 点 × 3 档 × N=5，p = 0.0079 |

**转入论文撰稿**，按评审给的 7 节骨架推进。若后续有余力，再补
「缺陷定位 → `LatAware` 靶向修复 → 2D 边界收缩验证」Case Study 到第 6/7 节。

---

## 6. 请评审确认的 3 件事

1. **主图排版**是否可用？当前为「上三图 + 右上碰撞率 + 下净距」。
   若需要改成评审原述的「左三图 / 右统计」严格对半，我可以重排（0 仿真）。
2. **`cut_in` 搜索上界**我实现为"超界告警"而非"静默钳制"，是否符合预期？
   （钳制会改写数据，故未采用。）
3. 冻结后的**论文骨架**是否就按 ROUND_02 §P2-Q9 的 7 节推进，
   还是需要先看某一节的草稿再定。
