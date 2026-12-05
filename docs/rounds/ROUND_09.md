# ROUND 09 —— 裁决 (i) 执行：`cut_in_fast` 加限定说明

**日期**：2026-12-05
**CARLA 预算**：0
**对应裁决**：ROUND_08 §4「与既有裁决的冲突」→ 选 **(i)**

---

## 1. 执行内容

`SECTION_07.md` §7.3 路线图第 3 条追加限定，避免与 ROUND_05 的拍板
（"本轮也不加 `cut_in_fast`"）产生表面矛盾，同时不让读者误以为该族已实现：

> 3. **Physics-consistent fast-merge and occlusion variants.** Introduce a dedicated
> `cut_in_fast` family with realistic urban merge speeds — **note that this family is not
> part of the v1 frozen dataset reported here** (Section 5.3 retains the v1 slow-merge
> specification and leaves faster-NPC merges to this phase) — alongside a curved-road or
> higher-speed `cutout_reveal` setup …

交叉引用自洽性已核：`SECTION_05.md` §5.3 原文即写 "separate faster-NPC merges for future work"，
与新增句互相呼应。

**未改动**：`SECTION_05.md`、`SECTION_04.md`、`SECTION_06.md` 本轮零改动。

---

## 2. 仍待裁决：ROUND_08 §3 的 B1–B4（4 处差异，正文未改）

| # | 位置 | 差异 | 我的建议 |
|---|---|---|---|
| **B1** | `SECTION_04.md:38` | 交叉引用写 "Section 6.7"，非确定性实证在 §6.9 | 改正文（纯笔误，1 字符级） |
| **B2** | §4.2 阶段 2 | 正文称"排序相邻区间 + 迭代探测至子预算耗尽"；实现为"取最高 `danger_score` 单点、只探 2 个中点一次"（`generator.py:525-537`） | **改正文对齐实现**。改实现属于 Phase 2 搜索升级，且会改变已冻结的搜索结果，不应回填到 v1 论文 |
| **B3** | §4.3 | 正文写候选评分用 `mean`；实现用 `max`（`generator.py:320-323`） | 改正文（改一个词） |
| **B4** | §4.3 | 正文写 "failure vs. non-failure"；实现用原始碰撞标志（`generator.py:315`） | 改正文为 "different collision outcomes"，并补一句说明 2D 加密只用碰撞标志、不读 `valuable` 判定（与 §4.1 的隔离红线一致） |

**建议整体口径**：B1–B4 全部"改正文对齐代码"，不改任何实现。
理由：v1 数据已冻结、第 6 节全部数字基于当前实现；反过来改代码会让第 6 节作废。

若同意，下一轮我一次性改完并推 `round-10`，同时接收 `SECTION_01.md` / `SECTION_02.md` / `ABSTRACT.md`。

---

## 3. 状态

| 项 | 值 |
|---|---|
| 论文文件 | 03 / 04 / 05 / 06 / 07 五节齐备 |
| 待补 | 01（Intro）、02（Related Work）、Abstract |
| 待裁决 | B1–B4（见 §2） |
| 单测 | 257 项通过 |
| 冻结数据 | 未改动（231 / 48） |
| CARLA | 已关闭 |
