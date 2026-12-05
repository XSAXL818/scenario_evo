# ROUND 08 —— 落盘第 4/5/7 节 + 核对报告（正文零改动）

**日期**：2026-12-05
**对应评审**：[GEMINI_REPLY_07.md](GEMINI_REPLY_07.md)
**本轮 CARLA 预算**：0 次有效仿真（仅为验证车道宽溯源启动过一次只读会话，无场景运行）
**原则**：按指令只落盘 + 只核对 + 只在本文档标差异，**未改动三节正文任何一字**。

---

## 1. 落盘结果

| 文件 | 行数 | 说明 |
|---|---|---|
| `docs/paper/SECTION_04.md` | 53 | 自适应边界搜索与覆盖报告（原样） |
| `docs/paper/SECTION_05.md` | 47 | 实验设置（原样） |
| `docs/paper/SECTION_07.md` | 33 | 讨论、局限性与结论（原样） |

`docs/paper/SECTION_06.md` 按指令完成 4 处笔误清理（见 §3），现 364 行。

---

## 2. 核对结果 A：通过项（26 项）

| 类别 | 核对内容 | 结果 |
|---|---|---|
| **公式** | §4.1 `danger_score = 1/(1+max(0,min_clr)) + I[min_clr≤0]` | 与 `value.py` `search_guidance` **逐字一致** |
| **符号** | `search_guidance` / `evaluate_result` / `classify` / `refine_edge` / `Generator.search` / `Generator.search_2d` | 全部真实存在（`classify` 在 `value.py:234`，`refine_edge` 在 `generator.py:464`） |
| **常量** | `GAP_BINS=(5,10,15,20,30)`、`ALT_GAP_BINS=(4,8,12,16,24)`、25%/20% 分箱步长 | 与 `report.py:28-29,104` 一致 |
| **网格** | `3×3` 粗网格 = 9 次；`B=14`；至多 5 次加密 | 一致（14−9=5） |
| **邻居** | `(1,0)`、`(0,1)`、`(1,1)`、`(1,-1)` | 与 `generator.py:311` 一致 |
| **本体** | 10 族 × 3 类 = 30 槽位 | 一致 |
| **Fisher** | `0/5 vs 5/5 → p=0.0079`；对照组 `p=1.00` | 一致 |
| **地图** | `1.0-6c726a4a3`、`Town10HD_Opt`、`Δt=0.05 s`、23 条限速路（19×40mph + 4×50mph） | 全部与实测/代码一致 |
| **车道宽** | `W_lane = 3.5 m` 标注为 OpenDRIVE 实测 | **本轮实测复核通过**：全图 168 条 driving 车道宽度**全部恰为 3.500 m**，两条路线采样的 26+22 条亦为 3.500 |
| **horizon** | 12 s（re-anchor 前）／15 s（修复后）／16–18 s（多车） | 与 `suite_runtime.py` 各分支一致 |
| **参数** | 行人 `0.6 s` cosine ramp；cutout `3.5 m / 2.8 s / lookahead 14 / steer ≤0.35`；`CUT_IN_VALID_TRIGGER_MAX_S=5.0` | 一致 |
| **SUT** | 三档 profile；`min(max_speed, v_limit − speed_lim_dist)` 钳速；`--target-speed` 未注入 `max_speed` | 与 `behavior_agent.py:69,230` 及 `generator.py:67` / `value.py:382` 一致 |
| **数据集** | 231 / 228 / 48；`B=14×3=42`；`N=5×2×3=30`；137 条回放；20 格敏感性 | 全部与 `results/` 一致 |
| **漏斗** | 51.5%(119/231)、40.3%、10.4%、0.9%、11.3% | 与 `coverage_report.json` 一致 |
| **嵌套** | `3 < 5 < 6`、12 个共享格点、零违反 | 与三份 2D 结果一致 |
| **cutout** | `27.0 → a_lat 10.165`、`27.7 → 1.160`、`≥35.2 m`、`a_req ≤0.74` | 与 `search_1d/cutout_reveal_los.json` + 二分实测一致 |
| **空类** | `actuation_limited=0`、`self_induced_unavoidable=0`、5/30 槽位 | 一致 |
| **非确定性** | `gen_normal_t9` 归档撞 / 复跑 0-5；`0.437–0.627 m`；子步锁 `0.0582→0.0744 m` | 与 `results/reproducibility/` 一致 |

---

## 3. 核对结果 B：需你裁决的 4 处差异（**未改正文**）

### B1. §4.4 交叉引用指向错节（1 行，建议直接改）

`SECTION_04.md:38`：

> As we document empirically in **Section 6.7**, fixed-step synchronous execution … is not bitwise deterministic

非确定性实证在 **§6.9**（§6.7 是 `cutout_reveal` 阴性结论）。§7.1/§7.2 引用的是 6.7/7.2 与 6.9 均无此问题，仅此一处。

### B2. §4.2 阶段 2 描述的机制比实现更强（建议改措辞）

正文："rank **adjacent coarse intervals** by the maximum `danger_score` of their endpoints and probe interval midpoints **until either a failure is discovered or the probing sub-budget is exhausted**"

实现（`generator.py:525-537`）：粗扫无碰撞时，取 **`danger_score` 最高的单个点**，只探它左右各半个步长的 **2 个中点，一次，无循环、无"直到发现失败"的条件**。

差异：① 排序对象是"单点"而非"相邻区间"；② 探测是固定 2 点而非迭代到子预算耗尽。

### B3. §4.3 候选评分写"mean"，实现是"max"（建议改一个词）

正文："Each candidate transition pair is scored by the **mean** `danger_score` of its endpoints"

实现（`generator.py:320-323`）：`score = max(danger_score(r1), danger_score(r2))`。

### B4. §4.3 分界判据写"failure vs. non-failure"，实现是"collision vs. no collision"

正文："whose endpoints yield different binary outcomes (**failure vs. non-failure**)"

实现（`generator.py:315`）：`bool(r1["collision"]) != bool(r2["collision"])`。

这与本框架"判定与引导严格隔离"的红线相关：2D 加密用的是**原始碰撞标志**，
不是 §3 的 `valuable` 判定。若要严格表述，应写 "different collision outcomes"。

---

## 4. 核对结果 C：一处与既有裁决的冲突（需你确认）

`SECTION_07.md` §7.3 路线图第 3 条：

> Introduce a dedicated **`cut_in_fast`** family with realistic urban merge speeds …

而 **ROUND_05 的拍板**（你上一轮的 [P0-Q1]）明确选 (b) 并写明"**也不要加 (c) `cut_in_fast`**"。

两种可能，需你裁定：
- (i) §7.3 属"Phase 2 未来工作"，与当时"本轮不加"不冲突 → 正文可保留，但建议在 §5.3 或 §7.3 注明"该族列入 Phase 2，v1 冻结数据中不存在"，避免读者误以为已实现；
- (ii) 该条本就不该写 → 由你给出替换措辞。

---

## 5. SECTION_06.md 笔误清理（已按指令完成）

| # | 位置 | 修正 |
|---|---|---|
| 1 | 第 102 行 | `$` + Tab + `imes$` → `$\times$` |
| 2 | 第 159–160 行 | 删除残缺半截句（`"These are precisely the two corner points… they are the"`） |
| 3 | 第 166–170 行 | 旧口径"leaves exactly two cells" → 改为"见证点"表述：`(10.0,7.5)` 为唯一、`(16.0,4.5)` 为两者之一 |
| 4 | 第 183–186 行 | "corner B isolates the *only* advantage" → "is *one of the two* cells…（另一为 `(12.0,6.0)`）" |
| 5 | 文末 | 删除已解决的「需要评审定夺的 3 处」块（Q1–Q5 已全部拍板） |

行数 375 → 364。

---

## 6. 状态

| 项 | 值 |
|---|---|
| 论文文件 | 03 / 04 / 05 / 06 / 07 五节齐备 |
| 待补 | `SECTION_01.md`（Intro）、`SECTION_02.md`（Related Work）、`ABSTRACT.md` |
| 单测 | 257 项通过 |
| 冻结数据 | 未改动（231 / 48） |
| CARLA | 已关闭 |

**下一步**：等你裁定 §3 的 B1–B4 与 §4 的冲突项；若不需我改动，我就在下一轮直接接收 Intro / Related Work / Abstract 三节。
