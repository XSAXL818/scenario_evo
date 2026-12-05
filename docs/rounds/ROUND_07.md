# ROUND 07 —— 执行 5 条裁决 + 一处集合措辞勘误

**日期**：2026-12-05
**对应评审**：[GEMINI_REPLY_06.md](GEMINI_REPLY_06.md)
**本轮 CARLA 预算**：0（纯文档与出图）
**状态**：ROUND_06 的 5 个待裁决已全部执行；第 3、6 节草稿进入待终审状态。
**Phase 2 决策**：等待老板在「收完本版初稿」与「直接进 Phase 2 重构」之间拍板，本轮不动代码架构。

---

## 1. 勘误（评审第 2 条，务必修正项）

评审指出 `ROUND_06.md §4.3` 把 `(16.0, 4.5)` 称为 `F_normal \ F_cautious` 的"唯一见证点"有误。
**核实成立**：

```
F_normal \ F_cautious    = {(12.0, 6.0), (16.0, 4.5)}   ← 2 个
F_aggressive \ F_normal  = {(10.0, 7.5)}                ← 1 个
```

已修正两处：

| 文件 | 修正 |
|---|---|
| `docs/paper/SECTION_06.md` §6.4 | 改为「两条严格包含共 **3 个**见证点」；(10.0,7.5) 唯一、(16.0,4.5) 两之一；并说明为何仍选它做 N=5（落在远距慢速边界，与"三档全失败的近距边界"解耦），同时明确**不声称它是唯一可选点** |
| `docs/rounds/ROUND_06.md` §4.3 | 加 **ROUND_07 勘误**块，保留原文并给出正确表述，不篡改历史记录 |

---

## 2. 五条裁决执行情况

| 裁决 | 执行 |
|---|---|
| **Q1 分母 231 vs 228** → 选 (b) 维持 231 + 正文脚注 | 已就位：`SECTION_06.md` §6.2 的 *Counting caveat* 脚注说明"报表仅在 valuable 间去重，全量去重为 228，valuable 不变"；未改 `report.py` |
| **Q2 不补"全部变碰撞"翻转分析**，改为如实拆解 | **已采纳并改写**：§6.2 新增 *Decomposing the 40.3%* —— `cut_in` 的可修锚定缺陷（修后 `t ≤ 4.5 s` 全部 `valid=True`）与晚触发的**结构固有**（NPC 3.5 m/s vs ego 7.2 m/s）分开陈述，并注明历史 48 条早于修复、应读作**可修份额的上界**；其余分布 `cutout_reveal 20 / queue_occupy 13 / brake_then_merge 11` |
| **Q3 §6.9 留在 Results** | 保持原位，未移动；Limitations 留待第 7 节呼应 |
| **Q4 两类为空：正文一句话 + 细节留 Limitations** | 已在 §6.10 加一句："Both branches are exercised by regression unit tests, so the emptiness is a property of this dataset rather than of untested code; the detailed consequences are discussed in Section 7." |
| **Q5 §6.4 彻底改用共享 12 格点严格嵌套** | 已采纳（ROUND_06 即已改）；本轮仅补第 1 条的措辞 |

---

## 3. 主图同步（评审第 1 条建议）

上排子图标题改为**共享格点口径**，与 §6.4 完全一致：

| 档位 | 原标题 | 现标题 |
|---|---|---|
| cautious | valuable 4/14 | **3/12 shared (4/14 total)** |
| normal | valuable 7/14 | **5/12 shared (7/14 total)** |
| aggressive | valuable 7/14 | **6/12 shared (7/14 total)** |

实现方式：`plot_profile_discrimination` 先载入三档结果求共享格点交集，再按交集计数；
中英双版同步重生成（`figures/main_figure_profiles{,_en}.png`）。

---

## 4. 当前状态

| 项 | 状态 |
|---|---|
| 主实验数据 | 冻结（231 运行 / 48 valuable），本轮未动 |
| 第 3 节 | `docs/paper/SECTION_03.md` v1，待终审 |
| 第 6 节 | `docs/paper/SECTION_06.md` v2（含本轮 3 处修正），待终审 |
| 主图 | 中英双版 v3（共享格点口径） |
| 单测 | 257 项通过 |
| 代码架构 | **未改动**（等 Phase 2 决策） |

---

## 5. 等老板拍板的唯一事项

评审与老板之间尚待对齐的战略节奏：

- **路线 A：先收初稿** —— 用现有冻结数据写完第 4、5、7 节 + Intro/Abstract，
  形成一份完整可投的轻量论文，之后再启动 Phase 2；
- **路线 B：直接进 Phase 2** —— 暂停撰稿，先做框架重构
  （运行器解耦 + 有效执行率；注意 `self_induced_unavoidable` 的解锁需改 SUT 而非换地图，
  详见 ROUND_06 后我提供的代码核查）。

风险对比（供参考，不代替拍板）：

| | 路线 A | 路线 B |
|---|---|---|
| 现有 48 样本与第 3/6 节 | 直接可用 | 重构后可能需重冻结，草稿部分作废 |
| 论文完整度 | 可投（贡献偏"判据 + 边界刻画"） | 更强（多 SUT / 多地图），但周期长 |
| 风险 | 审稿人可能问"只对一个内置 agent" | 重构期间无产出，若超期则两头空 |
