> **完整台账见 [EXPERIMENT_LEDGER_FULL.md](EXPERIMENT_LEDGER_FULL.md)**（由 scripts/ledger.py --render 从 jsonl 生成，覆盖全部条目）。
> 本文件为手写摘要，可能滞后于 jsonl；以 jsonl 与 FULL 版为准。

# 实验台账（EXPERIMENT LEDGER）

**唯一事实来源**。任何"我们发现了 X"的说法都必须能指到本文件的一条记录。
专家提案、论文主张、交接说明都从这里取数；与本文冲突的一律以本文为准。

字段约定：

| 字段 | 含义 |
| --- | --- |
| ID | `L<轮次>.<序号>` |
| 假设 | 一句话、可否证伪 |
| 设计 | 条件 / 案例 / 重复数 / 成本 |
| 结果 | 关键数字 |
| 判定 | `supports` / `refutes` / `inconclusive` |
| 产物 | 输出目录或报告 |

---

## L0.1 · 合作基线是否比对抗条件"更危险"（min RSS）

- **假设**：对抗生成器能制造比"让交通自由流动"更深的 RSS 违例。
- **设计**：5 个案例的合作基线（`--mode cooperate`）对比既有对抗条件；0 token。
- **结果**：合作基线 min RSS 均值约 **−13.2 m**（−8.71 / −15.16 / −14.43 / −12.67 / −15.19），
  比所有对抗条件更深（monotone −4.42、rule −3.83、none −2.25、full −1.19）。
- **判定**：**refutes**（假设被推翻）。→ min RSS 不能作为场景难度指标。
- **产物**：`outputs/cooperative_baseline/reference.json`、`PAPER_RESULTS.md` §0b

## L0.2 · 生成器是否相对合作基线恶化舒适性

- **假设**：生成器相对合作基线增加 jerk 暴露。
- **设计**：8 个案例的合作基线 + 既有运行，按矩阵分组；0 token。
- **结果**（Δjerk 暴露，正值=更差）：

  | 矩阵 | 条件 | n | Δjerk |
  | --- | --- | --- | --- |
  | brake_then_merge | online_full | 3 | +2.10 |
  | brake_then_merge | online_monotone | 3 | +2.03 |
  | brake_then_merge | online_none | 2 | +1.42 |
  | queue_chain | online_monotone | 3 | −0.12 |
  | queue_chain | rule | 3 | +1.27 |
  | random | random | 4 | −2.49 |
  | interval / task_comfort | online_monotone | 1+1+1 | −2.05 / −2.30 / −2.60 |

- **判定**：**supports（仅限 brake_then_merge，且未做统计检验）**。
  队列族不成立；随机基线为负值，说明退化不是噪声。
- ⚠️ **已被 L1.1 推翻**：全量重算 48 次运行后，`case_000002_orig` 的 monotone 为 −1.02 s（n=8），
  `case_000003` 的 monotone 从 n=3 的 +2.03 降到 +0.86 s（n=7），且 0 token 的 rule 为 +0.07 / +0.89。
  本条保留为历史记录，**不得再被引用为主张**。
- **产物**：`outputs/relative_degradation.json`、`scripts/show_degradation.py`

## L0.3 · 舒适性退化是否只是合并口径的假象

- **假设**：合并所有族后 Δjerk 为正（即退化普遍成立）。
- **设计**：按族拆分同一批运行。
- **结果**：合并后 monotone Δjerk ≈ **−0.13**（正负抵消）。
- **判定**：**refutes**。→ 必须按族报告，任何合并口径结论无效。
- **产物**：同上；`FRAMEWORK_COMPLETE.md` §4

## L0.4 · 换道动作是否真的能并入自车车道

- **假设**：`merge` 动作能让侧车进入自车车道中心。
- **设计**：脚本化钩子强制 `merge`，0 token（`scripts/probe_merge.py`）。
- **结果**：横向偏移 **3.5 m → 0.005~0.009 m**，`merged=True`，无碰撞（cutin 与 queue_occupy 两族均验证）。
- **判定**：**supports**。
- **产物**：`outputs/probe_merge/`、`outputs/probe_merge_a3/`

## L0.5 · 固定策略是否遵守红灯

- **假设**：自车在冻结红灯前会停下（否则规则维度无意义）。
- **设计**：`cutin_online` + `--duration 12` + `--rule hold_red_nearest`，0 token。
- **结果**：自车 final progress **64.74 m**，停止线 **67.0 m** → 停在红灯前 2.26 m，`crossed_while_red=false`。
- **判定**：**supports**。
- **产物**：`outputs/rule_effective2/`

---

## 待验证队列

| ID | 假设 | 阻塞点 |
| --- | --- | --- |
| H1 | ~~brake_then_merge 上 Δjerk > 0 可通过统计检验~~ | **已由 L1.1 否证，关闭** |
| H2 | 队列族上 LLM 中性是机制限制而非样本不足 | 需 queue_chain n≥6 |
| H3 | 舒适目标降低 jerk 是提示词副作用而非机制限制 | 需 8 s 窗口对照（L1.4 指出原对照窗口不一致） |
| H4 | 其他族的合作基线可比性（cutin 基线 +7.59 m）是否说明族的"安全空间"不同 | 需跨族归一方式 |
| H5 | 存在"同等自车运动量下更差"的残差吗（即严重度是否可度量） | **下一轮首选**：放行速度剂量-响应基线，15 次确定性运行、0 token |

## 机器可读台账

`docs/process_records/experiment_ledger.jsonl` 与本文同步维护，用 `scripts/ledger.py --render` 生成表格。
追加式：**不改历史，推翻旧条目靠新条目**（如 L1.1 推翻 L0.2）。
