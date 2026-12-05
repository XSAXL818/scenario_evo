# ROUND 03 —— 补修 2 处判据 bug，并交出跨策略相图与一个坏消息

**日期**：2026-12-05
**对应评审**：GEMINI_REPLY_02（见本节 §6 归档说明）
**一句话结论**：评审的 2 处新 bug 经复核成立并已修；`cutout_reveal` 得到干净的
阴性结论；跨策略相图拿到判别性证据；但**同时发现历史结果存在运行间非确定性**，
`0.062 m` 的边界精度宣称必须撤回。

---

## 1. 本轮改动

| # | 条目 | 改动 | 位置 |
|---|---|---|---|
| A | 新 bug：`g_adm` 漏车道门控 | `lane_ok` 判定提到放大间距之前；`g_adm = max(gap, v_adm·t_min) if lane_ok else gap` | `value.py:819-825` |
| B | 新 bug：合规分支沿用实际接近速度 | 新增 `speed_cut` 与 `adm_closing`，按速度差扣减后传入 `reference_solvable`；返回 `admissible_closing_speed_mps` 便于审计 | `value.py:826-838` |
| C | `cutout_reveal` 物理合法化 | `evade` 单帧阶跃 → 余弦 S 型（`EVADE_RAMP_DURATION_S = 2.8`）；`lookahead 10→14`；`steer` 限幅 ±0.35 | `suite_runtime.py:19-25`、`:884-896` |
| D | 报表：无效运行计入 valuable | `data["valid"] is False` 的运行不再进入 valuable，单列为 `invalid_run_not_executed` | `report.py:200-210` |
| E | 报表：历史目录口径不一 | 新增 `EXCLUDED_DATASET_DIRS += knowledge_base` 与 `FORMAL_DATASET_PREFIXES`；默认只统计正式实验目录 | `report.py:34-44`、`:160-172` |

新增 2 条回归单测（邻道不抬高 `g_adm`；纯超速 + 投影接近速度可触发自致归因）。
**257 项单测全绿。**

采纳评审的 Q1 决策：**选 (b)**——保留双状态反事实作为判据能力，不硬造高速数据集。

---

## 2. 实验设置（本轮 CARLA 预算）

| 批次 | 运行数 | 用途 |
|---|---|---|
| `cutout_reveal` 余弦斜坡复验 | 8 | `evade_trigger_gap ∈ [12,22]` |
| `cutout_reveal` 加长触发复验 | 5 | `∈ [26,40]` |
| `cutout_reveal` 合法化阈值二分 | 3 | `27.0 / 27.7 / 28.0` |
| 跨策略 2D 相图 `cautious` | 14 | `side_spawn_distance × side_speed` |
| 跨策略 2D 相图 `aggressive` | 14 | 同上 |
| `cut_in` 窄带补点 | 6 | `trigger_at_s ∈ [7.60, 8.00]` |
| 复现性 repeat（同一 case） | 5 | `gen_normal_t9` |
| **合计** | **55** | 全部为新增仿真 |

所有实验均为 `--perception ground_truth`，主车 `BehaviorAgent`。

---

## 3. 结果

### 3.1 `cutout_reveal`：干净的阴性结论（回答 Q2）

余弦斜坡本身工作正常——横移平滑、斜坡期间 `a_lat` 仅 `0.1–1.2 m/s²`。
但出现了新的失败模式，且**不是**主车撞：

> `evade_trigger_gap = 20 m` 时，遮挡车在第 `2.15 s` 只横移了 `0.57 m`
> （目标应为 `3.06 m`），仍在自车车道内，于是**它自己追尾了静止障碍车**
> （`t = 9.55 s`，背景碰撞 `occluder ↔ obstacle`，`a_lat` 尖峰 `12.11`）。

根因：转向 PID 的跟踪滞后远大于斜坡本身。遮挡车让出车道（需横移 ≥ 2.65 m）
实际需要约 28 m 行程，而不是余弦理论给出的 13 m。

**二分得到合法化阈值：**

| `evade_trigger_gap` | verdict | `a_lat` | 暴露时自车距障碍 |
|---|---|---|---|
| 27.0 m | `invalid_unphysical` | **10.165** | 34.5 m |
| **27.7 m** | `not_a_failure` | **1.160** | 35.2 m |
| 28.0 m | `not_a_failure` | 0.987 | 35.9 m |

> **结论**：物理合法的 cut-out 必须在遮挡车距障碍 ≥ 27.5 m 时触发；
> 而在那个距离上自车仍有 35 m 余量（`a_req ≤ 0.74 m/s²`），
> `BehaviorAgent` 100% 通过。**该机制对本 ADS 不可判别**——
> 不是"主车不敏感"，而是"危险与物理合法互斥"。

这比 ROUND_01 的含糊说法强得多，可以写进论文作为一条**机制层面的阴性结果**。

### 3.2 跨策略 2D 相图：拿到判别性证据（回答 Q4）

同一场景族（`cutin_online`）、同一预算（14 次）、三档策略：

| 策略 | valuable | 失败区内的格子 |
|---|---|---|
| `normal` | 7 / 14 | (10,4.5) (10,6.0) (10,6.75) (12,6.0) (14,4.5) (14,5.25) (16,4.5) |
| `cautious` | **4 / 14** | (10,4.5) (10,6.0) (12,5.25) (14,4.5) |
| `aggressive` | 7 / 14 | (10,4.5) (10,6.0) **(10,7.5)** (12,6.0) (14,4.5) (14,5.25) (16,4.5) |

三处可引用的边界偏移：

1. **`(16.0 m, 4.5 m/s)`**：`normal`/`aggressive` 失败，`cautious` **通过**
   → 谨慎策略在远距慢速切入下确实更安全。
2. **`(12.0 m, 6.0 m/s)`**：`normal`/`aggressive` 失败，`cautious` **通过**。
3. **`(10.0 m, 7.5 m/s)`**：**只有 `aggressive` 失败**，另两档通过
   → 唯一的激进策略特有缺陷：与自车等速的近距切入，只有激进档会撞。

这三条正是论文第 6.2 节需要的"不同 ADS 策略安全边界偏移"证据。

### 3.3 `cut_in` 窄带：没有 `actuation_limited`，但原因与评审推测不同（回答 Q5）

`trigger_at_s ∈ [7.60, 8.00]` 共 6 次运行（含 1 点加密），**全部 `not_a_failure`**：

| t | verdict | `a_req` | min_clr |
|---|---|---|---|
| 7.60 | not_a_failure | 56.72 | 1.220 |
| 7.70 | not_a_failure | 67.55 | 1.236 |
| 7.80 | not_a_failure | 49.02 | 1.246 |
| 7.90 | not_a_failure | 56.32 | 1.267 |
| 8.00 | not_a_failure | 56.84 | 1.329 |
| 7.65 | not_a_failure | 56.20 | 1.247 |

`a_req` 高达 49–68 m/s²（远超 8.0），**但主车没有碰撞**（净距 1.22–1.33 m）。
说明这个区间的 `a_req` 奇异性来自"onset 瞬间对手还在邻道、净空极小"的投影，
而实际对抗中对手继续前进、接近速度迅速下降，主车得以避开。

> 因此 `actuation_limited = 0` **不是采样不足，而是这一族的 `a_req` 分布没有落在
> 4.0–8.0 窄带**：要么远低于（`decision_limited`），要么因邻道并排的投影而远高于极限
> （但实际不发生碰撞，判 `not_a_failure`）。这是判据口径的结论，不是补点能解决的。

### 3.4 ⚠️ 坏消息：运行间非确定性，边界精度宣称必须撤回（回答 Q6）

评审 Q6 怀疑 `bench_cutin_guided` 与 `generated_normal` 在 `t=7.5 / 9.0` 的矛盾
来自仿真随机性。**核实结果：评审方向正确，而且比预想更严重。**

先排除模板差异——两者配方与出生点**完全相同**：

```
bench_cutin_guided t=7.5/9.0 : distance=40.245 trigger_distance=8.625 npc_speed=12.6
generated_normal   t=7.5/9.0 : distance=40.245 trigger_distance=8.625 npc_speed=12.6
ego_spawn 相同 (-44.98, 114.96) yaw=-90.16
```

然后对同一 case（`gen_normal_t9`）复跑 5 次：

| 运行 | 碰撞 | 最小净距 | NPC 横移终值 |
|---|---|---|---|
| 归档（旧版运行器） | **是** | 0.193 m | 2.281 m |
| 复跑 1 | 否 | 0.627 m | 1.880 m |
| 复跑 2 | 否 | 0.437 m | 1.689 m |
| 复跑 3 | 否 | 0.626 m | 1.875 m |
| 复跑 4 | 否 | 0.584 m | 1.856 m |
| 复跑 5 | 否 | 0.466 m | 1.699 m |

**同一 case、同一配方：1 次碰撞，5 次全部不撞。** NPC 横移量在 1.69–2.28 m 间浮动。

> **必须撤回的宣称**：ROUND_01/02 中"边界分辨率 `0.062 m`"不成立。
> 当结果可在同一点翻转时，两位小数的边界没有意义。
> 论文必须改为报告"边界稳定区间宽度"，或对每个边界点做 N 次重复并报告翻转率。
> 证据文件：`results/reproducibility/repeat_flip_t9.json`。

### 3.5 报表口径修正：valuable 60 → 48

`report.py` 此前把 `valid=False` 的运行也计入 valuable。正式口径下：

| 指标 | ROUND_02 | **ROUND_03** |
|---|---|---|
| 扫描运行数 | 593（含历史目录） | **231**（仅正式实验目录） |
| valuable | 60 | **48** |
| 类别 | `decision_limited` 60 | `decision_limited` **48** |
| 覆盖族 | 5/10 | **5/10** |
| 互异签名 | 13 | **11**（备选 14） |
| Shannon / Chao1 | 2.282 / 15.25 | **2.1172 / 13.25** |

判定分布（231 次）：`not_a_failure` 64 / `valuable` 48 /
`invalid_run_not_executed` **93** / `invalid_unphysical` 24 / `invalid_unavoidable` 2。

> 正式目录里仍有 **93/231（40%）运行未按设计执行完**（`valid=False`）。
> 这是必须正视的比例：它说明当前运行器下场景"跑成"本身就不稳定。

---

## 4. 与上一轮对比

| 维度 | ROUND_02 | ROUND_03 |
|---|---|---|
| 判据 bug | 已修 4 处 | 又修 2 处（评审新发现） |
| `cutout_reveal` | 无合法实验 | **有合法实验 + 机制级阴性结论** |
| 跨策略证据 | 只有 `normal` | **三档齐备，3 处边界偏移可引用** |
| 边界精度宣称 | `0.062 m` | **已撤回，改为待测翻转率** |
| 统计口径 | 混入无效运行 | 仅正式目录 + 仅 valid 运行 |

---

## 5. 请评审的具体问题

### P0

**Q1. 40% 的正式运行 `valid=False`，该怎么办？**
判据侧已把它们排除，但根因在运行器：`cut_in` 的切入车常常没进入自车车道
（`cut_in_entered_lane=False`）就结束。三种处置：
(a) 调大 `horizon` / 放宽 `max_gap_m` 让事件跑完；
(b) 修正 `cut_in` 的执行逻辑（当前 `triggered and not cut_in_entered_lane` 时
    目标点是 ego 位置，但 NPC 速度受限，可能永远追不上）；
(c) 接受现状，只报告"事件完成率 60%"，把有效样本 48 个作为论文数据集。
请判断哪个对投稿最稳妥。

**Q2. 非确定性之下，边界该怎么报？**
既然同一点会翻转，"精确边界"这一整条叙事都要改。请给一个可投稿的替代方案：
- (a) 每个边界点 N=5 次，报告翻转率与净距分布，边界表述为"\(\bar{x} \pm s\)"；
- (b) 放弃边界精度，改用"失败区面积的 Monte-Carlo 估计"；
- (c) 提高确定性（固定 seed / 单线程物理 / 关闭异步），先让复现率达标再谈精度。
我倾向 (c) 优先、失败则 (a)，但不确定 CARLA 1.0 能否真正做到逐次可复现。

### P1

**Q3. 三处边界偏移（§3.2）够不够支撑论文第 6.2 节？**
判别性最强的格子是 `(10.0, 7.5)`（仅 aggressive 失败）。要不要围绕这个点
做一次加密（`dist ∈ [8,12]`、`speed ∈ [6.5,8.0]`，约 12–16 次）以确认它不是翻转噪声？

**Q4. `cutout_reveal` 的阴性结论（阈值 27.7 m）怎么写最有力？**
我认为它证明"该机制与物理合法性互斥"，但需要一句审稿人无法反驳的表述，请给。

### P2

**Q5. Table 1 常数表：评审上一轮给了 ISO/RSS 出处，我尚未逐条核对原文。**
执行方无法访问标准原文，只能转述。论文里是否应写成"typical range cited in
ISO 15622 / RSS (Shalev-Shwartz et al. 2017)"这种弱引用，还是必须精确到条款号？
若必须精确，请指出哪几条是硬要求、哪几条可以弱引用。

---

## 6. 备注

- 评审原文（ROUND_02 回复）已在 `docs/rounds/` 下以 `GEMINI_REPLY_02` 归档；
  若未归档，请以本轮对话中的文本为准。
- 本轮新增证据文件：`results/reproducibility/repeat_flip_t9.json`、
  `results/search_2d/cutin_online_{cautious,aggressive}_phase.json`。
- CARLA 已在实验结束后关闭。
