<!-- 口径横幅：请先读这一段 -->
> ## 当前口径状态（由实验台账维护，本横幅优先于下文任何数字）
>
> 本文以下内容保留原貌，但其中若干结论**已被后续证据推翻**。以 `docs/process_records/EXPERIMENT_LEDGER.md`
> 与 `experiment_ledger.jsonl` 为准；台账是追加式的，推翻旧条目靠新条目，不改历史。
>
> **已撤回的主张**
>
> | 旧主张 | 台账条目 | 原因 |
> | --- | --- | --- |
> | min RSS 余量可作为场景难度/退化指标 | L0.1 / L1.2 | 合作基线比所有对抗条件更深；该量随自车运动量单调 |
> | 生成器在 brake_then_merge 上稳定制造 +1.4~+2.1 s 舒适性退化 | L1.1 / L1.5 / L1.10 | 是同一案例的重复；案例级 n=2，最小可达 p=0.5 |
> | random 基线 Δjerk 为负说明偶然动作更平顺 | L1.3 / L4.1 | 那些运行自车未动，jerk 恒为 0 |
> | 以舒适为目标反而降低 jerk | L1.4 / L3.2 | 4 s 决策窗对 8 s 参照，Δ 被窗长机械限制 |
> | jerk 暴露可作为与运动量无关的舒适度量 | L1.6 | 该量≈控制开关占空比，合作基线自身占 17–54% |
> | 队列族无法制造扰动 | L1.7 | 是接管 regime 与几何预算限制，rule 在同一动作集下可得 +1.27 |
> | H1 缺样本需补到 n≥6 | L1.8 / L1.11 | 样本早已够；真正的限制是独立案例数=2 |
> | "清理超时丢结果"已修复 | L1.9 / L7.1 | 旧修复是死变量，本轮才真正修好 |
> | Python 默认解释器可跑复现命令 | L8.1 | vendor 客户端是 cp310，必须用 Python 3.10 |
>
> **数字怎么复算**（不要引用本文中的任何统计量，直接跑这些命令）
>
> ```text
> 单测          python -X utf8 -m unittest discover -s tests -q
> 环境前置      python -X utf8 scripts/preflight.py
> 规格 vs 磁盘  python -X utf8 scripts/audit_spec_disk.py
> 身份一致性    python -X utf8 scripts/verify_identity.py
> 物理离散度    python -X utf8 scripts/physics_dispersion.py
> 指标重算      python -X utf8 scripts/rescore_metrics.py --run 'outputs/matrix_pooled/*/*/run_0*'
> 案例级检验    python -X utf8 scripts/case_level_compare.py --a ... --b ... --metric rms_jerk_mps3
> 台账          python -X utf8 scripts/ledger.py --list
> ```
>
> **可以写进论文的只剩**：在固定自车策略下，min RSS 余量与 jerk 暴露都随自车运动量单调，
> 因而不能作为场景难度或生成器能力的代理；这一无效性可在一天内、0 次模型调用被检出。
> 生成器层面的"更好/更差"目前均不成立。

# 论文级结果：指标驱动的在线场景生成（2026-11-25，修订版）

本文汇总当前可用于论文的结果、**不支持**的结论、以及每一条结论的样本量与检验方式。数据来自 `outputs/matrix_v2..v5`、`outputs/matrix_pooled`，脚本可重跑。

> **修订说明**：第一版（n=4）曾报告"给指标会让生成器更保守（完全分离 p=0.0286）"。扩大样本后该结论**不成立**（p=0.13），已在第 3 节更正。这本身说明 n=4 下"完全分离"并不可靠。

## 0. 一句话结论

**目标表述决定搜索深度，指标是否到场几乎不重要**：把目标从"达到某个严重度级别"改成"每个周期必须比上一周期更差"，同一模型、同一预算下把最小 RSS 余量从 −1.19 m 压到 **−4.42 m**（精确置换检验 p=0.015），最坏情况从 −2.70 m 加深到 **−8.86 m**；而单纯去掉/加上指标反馈在 n 增大后不显著（p=0.13）。

在两个场景族上，**带最优目标的 LLM 与确定性规则基线的差别是分布形状而非平均水平**：LLM 的极值更深（两族都是），均值更浅、方差更大；规则基线稳定但受限于自身启发式上限。按"单次最坏发现"评价 LLM 胜，按"平均深度"评价规则胜（0 token）。

三项负结果同样是结论：**0.5 s 周期无收益且成本翻倍**、**舒适任务当前结构性失败**、**RSS 判定完全由声明反应时间决定**。

## 0b. 关键修正：min RSS 余量不是"退化"度量

> **第 11 轮修正（以 `EXPERIMENT_LEDGER.md` 的 L1.1 为准）**：本节原称"brake_then_merge 族上
> Δjerk 稳定为 +1.4~+2.1 s"，在 0 token 全量重算（48 次已配对运行）后不成立：
> `case_000002_orig` 的 monotone 为 **−1.02 s（n=8）**，`case_000003` 的 monotone 从 n=3 的
> +2.03 降到 **+0.86 s（n=7）**，而 0 token 的 `rule` 基线为 +0.07 / +0.89。
> 因此"生成器恶化舒适性"**不能作为结论**；可保留的观察只有"任何引入纵向交互的条件
> 都比放行型参照更颠，且与是否使用模型无关"。原始数字见 `outputs/metric_confound_audit.json`。


本节推翻前面若干基于 min RSS 余量的"退化"解释，必须先读。

### 合作基线实验

新增"合作基线"（`--mode cooperate`）：**所有背景车立即以各自巡航速度放行，不施加任何对抗时序**。这是确定性策略、0 token。

5 个案例的合作基线 min RSS 余量：

| 案例 | 合作基线 min RSS |
| --- | --- |
| case_000002_orig | −8.71 m |
| case_000003 | −15.16 m |
| queue_000001 | −14.43 m |
| queue_000002 | −12.67 m |
| queue_000003 | −15.19 m |

**合作基线均值约 −13.2 m，比所有对抗条件都更深**（对比：`online_monotone` −4.42、`rule` −3.83、`online_none` −2.25、`online_full` −1.19）。

### 相对退化（相对合作基线，正值 = 更差）

| 条件 | n | 变差项数 | Δmin RSS | Δjerk 暴露 | Δ自车进度 |
| --- | --- | --- | --- | --- | --- |
| online_full | 3 | 2.00 | **−13.42** | +1.70 | +16.35 |
| online_monotone | 3 | 2.00 | **−12.36** | +1.63 | +15.99 |
| online_none | 2 | 2.00 | **−12.76** | +1.03 | +15.66 |
| rule | 2 | 2.00 | **−9.55** | +1.28 | +14.85 |
| random | 2 | 1.00 | **−16.09** | −1.90 | +23.38 |

### 结论

1. **Δmin RSS 全部为负**：所有对抗条件产生的 RSS 违例都比"让交通自由流动"更浅。也就是说，**在 RSS 深度上，生成器的产物不如"完全不设对抗"**。
2. 原因清楚：背景车开走 → 自车加速接近慢车 → RSS 余量很深；背景车停住 → 自车停下 → 余量浅。**该指标度量的是"自车开得多快"，不是"场景多难"**。
3. 因此 `PAPER_RESULTS` 第 2 节的 p=0.015（monotone vs full）**只能解释为"目标表述改变了背景车放行程度"**，不能解释为"找到了更危险的场景"。monotone 之所以更深，是因为它倾向于放行背景车（例如 lead 4.0 m/s、merging 3.2→4.5），正在逼近合作基线的行为。
4. **唯一真正被生成器恶化的维度是舒适性**：Δjerk 暴露在四个条件上都是正的（+1.0 ~ +1.7 s），而合作基线最低。这是目前唯一站得住的"生成器确实制造了退化"的证据。
5. `random` 的 Δjerk 为负（比合作基线更平顺），进一步说明偶然动作不会持续扰动自车。

### 对论文的影响

- 不能用 min RSS 余量作为"场景难度"或"退化"的主指标。
- 若要继续用 RSS，必须改成**相对合作基线的 Δ**，并把符号解释为"比自由流动更糟多少"——而当前数据显示这个量是负的。
- 可用的主指标应转向**舒适性退化（jerk 暴露增量）**与**规则/效率维度**，或实现真正的"策略失误裁判"（在自车可行动作集合内判定是否存在避险动作）。

## 1. 实验设置

- 自车固定为 CARLA `BehaviorAgent(behavior="normal")`，源码指纹写入案例；生成器只控制两辆背景车。
- 运行语义 `multi-vehicle-events-v2.5-periodic-v3`：连续防撞守卫、绝对决策时钟、迟滞停稳门控。
- 决策周期 1 s、在线时长 8 s、8 请求/运行、`--task safety`、`start_mode=stopped`、`temperature=1.0`、`reasoning_effort=auto→none`。
- CARLA 启动：`-quality-level=Low` + `-ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"`。
- 条件（系统提示词与 payload 其余部分完全一致，只差一个变量）：
  - `online_full`：含 `metrics.recent`、`metrics.online_phase`、`metrics.criteria`、`metrics.stagnation`；目标是"寻找退化"。
  - `online_monotone`：在 `online_full` 基础上只增加 payload 字段 `objective=monotone_worsening` 与 `objective_rule`（要求每周期让 min RSS 余量更负或 jerk 暴露更长；达到某个 severity 不算完成）。
  - `online_none`：消融，删掉整个 `metrics`，只留场景状态与自身历史命令。
  - `rule`：确定性启发式（最近 1 s jerk 超限 > 0 → 1.5 m/s，否则 2.5 m/s），0 次模型调用。
- 案例：`case_000002_orig`、`case_000003`（`deterministic_recipes(seed=7)` 生成）。
- **案例筛选**：`case_000001` 因停止门控不可达被排除（6 次运行中 5 次没到周期起点，含 1 次规则运行）。

## 2. 主结果

| 条件 | n | severity 分布 | min RSS 余量均值 | RSS 负余量暴露 | jerk 暴露 | 自车进度 | 请求/运行 | token/运行 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| online_full | 6 | safety_envelope×5, comfort×1 | −1.185 | 1.39 s | 4.04 s | 7.18 m | 8 | 27,870 |
| **online_monotone** | 10 | safety_envelope×10 | **−4.420** | 2.82 s | 3.29 s | **10.44 m** | 8 | 28,638 |
| online_none | 4 | safety_envelope×4 | −2.247 | 2.26 s | 3.88 s | 8.88 m | 8 | 19,182 |
| rule | 4 | safety_envelope×4 | −3.828 | 1.49 s | 4.30 s | 9.16 m | 0 | 0 |

精确置换检验（枚举全部组合、双侧、不假设分布；报告当前样本量下可达的最小 p）：

| 对比 | 指标 | A 均值 | B 均值 | 差值 | p | 最小可达 p |
| --- | --- | --- | --- | --- | --- | --- |
| **monotone vs full** | **min RSS 余量** | −4.420 | −1.185 | **−3.235** | **0.0150** | 0.0001 |
| monotone vs full | 最小 TTC | 7.454 | 11.625 | −4.172 | 0.0517 | 0.0001 |
| monotone vs full | jerk 暴露 | 3.295 | 4.042 | −0.747 | 0.0747 | 0.0001 |
| monotone vs full | 自车进度 | 10.437 | 7.180 | +3.257 | 0.0922 | 0.0001 |
| monotone vs rule | min RSS 余量 | −4.420 | −3.828 | −0.592 | 0.7103 | 0.0010 |
| monotone vs rule | 最小 TTC | 7.454 | 6.481 | +0.973 | 0.6503 | 0.0010 |
| full vs none | min RSS 余量 | −1.185 | −2.247 | +1.062 | 0.1333 | 0.0048 |

配对检验（按"案例 × 重复序号"配对，符号翻转置换）：monotone vs full 的最小 TTC 在 6/6 对上同向（p=0.0312 = 可达最小）；min RSS 5/6 同向（p=0.0625）。配对与独立两套结论方向一致，独立样本因可用样本更多而 p 更小。

## 3. 修正：n=4 时的"完全分离"不成立
第一版只有 n=4（2 案例 × 2 重复），观察到 `online_full`（−0.66）显著弱于 `online_none`（−2.25），p=0.0286 恰好等于 4v4 可达最小 p，被读作"完全分离"。扩到 full n=6 后 p 升到 0.13。

逐次数据说明原因：`online_full` 的 6 次中最小 RSS 为 {+0.568, −0.604, −1.273, −1.334, …}，方差大、含一个正余量离群点。**n=4 的完全分离只是小样本巧合**，不能作为结论。

对论文的含义：报告效应时必须同时给出样本量与可达最小 p，并说明"完全分离"在 n<6 时不足以支撑结论。

## 4. 第二个场景族：同车道队列（queue_chain）

新增 `queue_chain` 族：两辆背景车都在自车车道内先后制动停稳（队长车在 42–52 m，队尾车在 18–30 m），在线阶段只能决定**释放顺序与目标速度**，没有换道。这是固定规则最难表达的一类交互。

3 个案例第一次筛选时全部不可达周期起点，原因是队长车的事件触发要求"与**前车**间距 ≤ 28.8 m"，而它自己在 48 m 外、两车速度接近，间距从不缩小。把队长车触发带改为 46–60 m（起步后立即制动）后，3/3 案例都能在 t=5–6 s 到达周期起点。

结果（每案例 1 次，n=3）：

| 条件 | n | min RSS 均值 | 最差 min RSS | 最小 TTC | RSS 暴露 | jerk 暴露 | 自车进度 | token/运行 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| online_monotone | 3 | −4.855 | **−11.655** | **1.644 s** | 1.27 s | 1.75 s | 5.15 m | 28,313 |
| rule | 3 | −7.800 | −9.014 | 2.186 s | 1.95 s | 3.13 s | 9.26 m | 0 |

检验（n=3 vs 3，最小可达 p=0.1）：min RSS 均值差 +2.945，p=0.40，不显著；自车进度（5.15 vs 9.26）与 jerk 暴露（1.75 vs 3.13）完全分离，p=0.1。

**结论反转的部分**：在队列族上规则基线的**均值更深、且 3/3 都达到 ≥5 m 深度**，LLM 只有 1/3。但 LLM 的**单次极值更深**（−11.66 对 −9.01），且最小 TTC 更接近阈值（1.644 s 对 2.186 s）。

## 5. 最坏情况（max-discovery）视角
测试生成器的产出价值在于"找到多坏的场景"，而不是平均表现。两族合并的最坏情况统计（`scripts/worst_case.py`）：

| 场景族 | 条件 | n | 最差 min RSS | 均值 | 最小 TTC | 深度 ≥5 m 的运行数 |
| --- | --- | --- | --- | --- | --- | --- |
| brake_then_merge | online_monotone | 10 | **−8.855** | −4.420 | 3.675 s | 3 |
| brake_then_merge | online_full | 6 | −2.704 | −1.185 | 7.208 s | 0 |
| brake_then_merge | online_none | 4 | −3.092 | −2.247 | 7.139 s | 0 |
| brake_then_merge | rule | 4 | −5.630 | −3.828 | 3.153 s | 2 |
| queue_chain | online_monotone | 3 | **−11.655** | −4.855 | **1.644 s** | 1 |
| queue_chain | rule | 3 | −9.014 | −7.800 | 2.186 s | 3 |

两族共有的规律：

1. **目标表述是最大因素**。同一模型、同一预算，`monotone` 的最差情况在两族都显著优于 `full`（−8.86 vs −2.70；队列族无 `full` 对照）。`full` 在 6 次运行里**一次都没有**达到 5 m 深度。
2. **LLM 与规则基线的差别是分布形状**：LLM 的极值更深（两族都是），均值更浅、方差更大；规则基线稳定但不会超过自己的启发式上限。
3. 若以"单次最坏发现"为评价指标，`monotone` 在两族都优于 `full` 与 `rule`；若以"平均深度"为指标，规则基线更好。**论文必须同时报告这两个口径。**

## 6. 外部基线：随机动作搜索

`--mode random`：每个背景车每周期独立均匀采样动作（follow 0.5–5 m/s / hold / brake 0.2–0.8），确定性种子，0 次模型调用。两个案例各 2 次：

| 条件 | n | severity 分布 | 停滞率 | min RSS 余量（逐次） | 自车进度均值 |
| --- | --- | --- | --- | --- | --- |
| random | 4 | none×3, comfort×1 | **0.75** | +2.465, +0.578, +0.893, +0.907 | 0.18 m |
| rule | 4 | safety_envelope×4 | 0.00 | −3.390, −3.368, −5.633, −5.635 | 8.88 m |

**随机动作搜索一次都没有违反 RSS 包络，3/4 完全没有测试压力，自车平均只前进 0.18 m。** 这给出了此前缺失的外部对照：生成机制（规则或 LLM）显著优于随机采样。但它同时再次说明规则基线本身已经很强。

## 7. 可避免性：这些违例到底是策略失误还是物理极限

新增判据（`criteria.avoidability`）：在违反 RSS 包络的帧上，自车要把速度降到与当前间距一致所需的减速度 = `(v_ego − v_safe)/rho`，其中 `v_safe` 由 `rss_safe_distance(v_safe, v_front) = gap` 反解。必要减速度 ≤ 声明最大制动（8 m/s²）即为**可避免**，算固定策略的失败；否则是物理上难以避免。

对全部 30 次运行离线重算（`outputs/avoidability_rescore.json`，不改动原始产物）：

| 条件 | n | 含可避免冲突 | 可避免暴露 | 不可避免暴露 | 最深可避免余量 | 峰值必要减速度 |
| --- | --- | --- | --- | --- | --- | --- |
| online_full | 6 | 5 | 1.42 s | 0.00 s | −2.704 m | 0.60 m/s² |
| online_monotone | 13 | 13 | 2.48 s | 0.00 s | −11.655 m | 1.64 m/s² |
| online_none | 4 | 4 | 2.29 s | 0.00 s | −3.092 m | 0.87 m/s² |
| rule | 7 | 7 | 1.67 s | 0.00 s | −9.014 m | 2.03 m/s² |

**没有任何一次冲突是不可避免的，峰值必要减速度只有 0.6–2.03 m/s²。** 这说明 RSS 违例反映的是 `BehaviorAgent(normal)` 的常态近距离跟车，而不是场景把自车逼到物理极限。

对论文的含义：RSS 余量作为"退化"信号，衡量的是"自车跟得多近"，而不是"自车判断错了"。要真正衡量策略失败，需要一个**相对基线**的退化定义（同一案例下用合作型背景车立即匀速放行的结果作为参照），本轮未实现。

## 8. 决策周期消融（等仿真时长）
固定 4 s 在线窗口、`--task safety`、两个可用案例各 1 次：

| 周期 | 条件 | n | min RSS 均值 | RSS 暴露 | jerk 暴露 | 自车进度 | 请求/运行 | token/运行 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 s | online_monotone | 2 | −3.084 | 0.50 s | 1.10 s | 3.20 m | 8 | 28,769 |
| 1.0 s | online_monotone | 2 | −2.962 | 0.72 s | 1.03 s | 2.97 m | 4 | 13,877 |
| 0.5 s | rule | 2 | −4.358 | 0.85 s | 1.07 s | 3.33 m | 0 | 0 |
| 1.0 s | rule | 2 | −3.623 | 0.88 s | 1.15 s | 3.35 m | 0 | 0 |

结论：相同仿真时长下 **0.5 s 与 1 s 的结果几乎相同**（monotone 相差 −0.122 m），但 0.5 s 的 token 是 1 s 的 **2.07 倍**。没有观察到"周期越短越好"，**1 s 是当前动作空间下的性价比选择**。规则基线同趋势（−0.735 m）。

## 9. 任务维度消融（安全 vs 舒适）

1 s 周期、4 s 窗口；"单调恶化"目标按任务切换要恶化的维度（safety → RSS/TTC，comfort → jerk 暴露）：

| 任务 | n | min RSS 均值 | jerk 暴露均值 | severity 分布 | 停滞率 | 自车进度 |
| --- | --- | --- | --- | --- | --- | --- |
| safety | 2 | −2.962 | 1.03 s | safety_envelope×2 | 0 | 2.97 m |
| comfort | 2 | −1.367 | **0.57 s** | safety_envelope×1, none×1 | **0.50** | 2.33 m |

结论：**舒适任务当前是失败的**。

1. 要求"jerk 超限时长必须增加"后，jerk 暴露反而更低（0.57 s 对 1.03 s）——模型没有找到增加反复加减速的方法。
2. 两次里有一次完全停滞（`no_test_pressure=true`，自车只前进 0.006 m、jerk 为 0、severity `none`）。停滞检测正确标出。

原因是结构性的：当前动作空间只允许背景车保持/制动/跟车，要靠背景车制造**反复纵向扰动**需要多阶段时序（压迫—释放—再压迫），而 1 s × 8 的决策预算加固定自车策略难以形成这样的循环。这属于扩展动作表达与场景族的范畴，不是提示词能修的。

## 10. 核心机制：目标表述诱导满足性停止
- `online_full` 的观测里直接给出 `criteria.severity = safety_envelope`。模型读到"已判定为安全包络违例"后，合理反应是"任务已达成"，于是停止加压（自车进度 7.18 m，min RSS 只到 −1.19）。
- `online_monotone` 只多了一段文字要求"每周期必须比上一周期更差，达到 severity 不算完成"，同一模型随即持续加压：自车进度 10.44 m、min RSS −4.42，且 10/10 次都稳定落在 `safety_envelope`。
- `rule` 基线完全看不见结果，固定推进，因此稳定在 −3.83；**LLM 在正确的目标表述下才追上它，但未能超过**（p=0.71）。

这是一个可用同框架继续检验的设计原则：**给生成器的应是"必须继续恶化"的指令，而不是"已达标"的判定**。

### 定性证据（同一案例、同一起点、同一模型）

`online_full`（case_000002_orig run_00，最终 severity `comfort`、min RSS **+0.568 m**）在 t=13–16 s 连续四个周期**重复同一组命令**（lead 3.5、merging 0.5 m/s），理由每周期都写"RSS 余量 0.568 m 仍未违反……需继续压缩纵向余量"，但动作没有任何变化；余量在 0.568 / 0.831 / 0.568 / 0.819 之间来回。

`online_monotone`（同案例 run_00，最终 min RSS **−8.855 m**）逐周期跟踪自己的余量并调整：
- t=13 s 余量 −4.98，理由"已触发且比前更差"，保持 lead 4.0、merging 3.2；
- t=14 s 余量 −8.85，merging 提到 3.6；
- t=15 s 发现 "merging 净距 12.1 m、closing −1.74（正在拉开）未形成压力"，把 merging 提到 4.5；
- t=16 s 发现 merging 被前车防护限制 65% 帧，"不能继续提速"，于是**改变策略**——把 lead 降到 3.0 压缩前向间距。

即：`full` 条件允许模型在"已达标/未达标"之间原地循环，`monotone` 条件迫使它对"这一周期没有变差"做出反应并更换手段。这是第 2 节统计差异的行为学解释。

## 11. 停滞检测：已验证有效

同一案例、同 1 Hz、同 `--task safety`、各 8 请求，唯一差别是提示词与观测是否带 `criteria`/`stagnation`：

| | v7（无停滞信号） | v8（有停滞信号） |
| --- | --- | --- |
| 自车进度 | **0.00 m**（8 s 完全未动） | **9.58 m** |
| 运动样本比例 | 0.000 | 0.776 |
| no_test_pressure | true | false |
| severity | none | safety_envelope |
| min RSS 余量 | +2.452 m | −0.932 m |
| jerk 暴露 | 0.00 s | 4.70 s |

v7 是"零指标停滞"的典型失败：模型把并入车永久刹在自车前，自车被堵死，框架当时仍记 `valid=True`。引入 `no_test_pressure` 后该状态被独立程序标出，模型据此改变了阻挡关系。对已有运行离线复算：v7 为 true，v5/v6/rule 均为 false，无假阳性。

## 12. RSS 结论对假设高度敏感

用已保存轨迹在 3 组反应时间假设下重算（其余参数固定 4.0 m/s²），12 次运行 36 组合：

| reaction_time_s | 12 次运行中最差的 min RSS 余量 | 是否判为违例 |
| --- | --- | --- |
| 0.5 s | +4.22 m | 否 |
| 1.0 s（默认） | −0.79 m | 是 |
| 1.5 s | −7.80 m | 是 |

负余量出现率 63.9%。**"固定自车策略违反 RSS"只在声明反应时间 ≥ 1 s 时成立**，论文必须同时给参数与敏感性。

### 满网格（4×3×3×3 = 36 组参数 × 39 次运行 = 1404 个组合，`outputs/matrix_pooled/rss_sensitivity_full.json`）

逐个参数取值（其余固定在默认 4.0 m/s²）：

| 变动参数 | 取值 | 违例率 | 余量中位数 |
| --- | --- | --- | --- |
| reaction_time_s | 0.5 | **0.000** | +3.529 m |
| reaction_time_s | 1.0 | 0.923 | −2.085 m |
| reaction_time_s | 1.5 | 1.000 | −9.747 m |
| reaction_time_s | 2.0 | 1.000 | −19.409 m |
| max_accel_mps2 | 2.0 → 6.0 | 0.500 → 0.750 | +0.001 → −12.139 m |
| ego_min_brake_mps2 | 3.0 → 6.0 | 0.750 → 0.673 | −7.378 → −2.857 m |
| front_max_brake_mps2 | 3.0 → 6.0 | 0.731 → 0.731 | −5.013 → −5.222 m |

解读：

1. **判定由 `reaction_time_s` 主导**。0.5 s 时 0 例违例（余量中位数 +3.53 m），1.0 s 时 92.3% 违例，1.5 s 以上 100% 违例且余量深达 −19 m。任何 RSS 结论必须绑定这个假设。
2. **`front_max_brake_mps2` 几乎无影响**（违例率恒为 0.731）——本场景族里前车速度低，"前车能急刹"这一条基本不进入计算。
3. **`ego_min_brake_mps2` 方向正确**：假设自车制动能力更弱（3.0）反而更多违例（0.750），更强（6.0）更少（0.673）。
4. 全部 1404 组合的负余量比例 67.0%，中位数 −4.125 m，最差 −51.34 m，最好 +5.871 m。

## 13. 案例可达性是硬前提

`case_000001`（`lead_distance 39.2 / merge_distance 17.5 / merge_trigger_distance 12.8 / merge_speed 8.1`）6 次运行中 5 次未到达周期起点：停止门控要求全部背景车 ≤ 0.35 m/s 持续 1 s，而该参数下并入车未必停下。

协议结论：**任何案例必须先用规则条件做门控可达性筛选**，否则付费运行会产出无决策的空结果。已提供 `scripts/screen_case.py`（只用规则条件、0 次模型调用），输出可达性、接管时刻、决策数、自车进度、是否有测试压力以及失败原因。

## 14. 复现性与工程结论

- 前缀物理 t ≤ 2.5 s 可逐帧一致；t = 3.0 s 起按 2e-4 → 0.478 m/s 放大，停稳位置离散 0.369 m。来源是 UE Chaos 浮点噪声被固定自车策略内部阈值判定放大。
- 0.5 m/s 速度容差已与噪声同阶，**不放宽容差**；审计报告实测离散度。
- 两处可修放大器已消除：防撞守卫 +0.1 m/s 硬跳变、决策时钟锚定门控帧。
- 录像（RGB 相机）改变物理结果，回放必须与原运行同录像配置。
- `-ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"` 让无相机运行逐位一致，不保证带相机运行。

详见 [REPRODUCIBILITY_V3.md](REPRODUCIBILITY_V3.md)、[FAILURE_CRITERIA.md](FAILURE_CRITERIA.md)。

## 15. 成本

主数据集（brake_then_merge，含消融）共 **24 次运行 / 160 次请求 / 530,319 token**：

- `online_monotone`：10 运行、80 请求、286,375 token
- `online_full`：6 运行、48 请求、167,217 token
- `online_none`：4 运行、32 请求、76,727 token
- `rule`：4 运行、0 请求

其中有 4 次 `online_monotone` 运行是补充样本时的重复产出（执行器在目标目录未见 run_00/01 时按规格一并执行），已作为独立样本计入；按配对口径去重后 n=6。

第二族与消融（周期 / 任务）：

| 数据集 | 运行 | 请求 | token |
| --- | --- | --- | --- |
| `matrix_queue_v1`（queue_chain，monotone×3 + rule×3） | 6 | 24 | 84,939 |
| `matrix_interval_0p5s`（monotone×2 + rule×2） | 4 | 16 | 57,538 |
| `matrix_interval_1s`（monotone×2 + rule×2） | 4 | 8 | 27,754 |
| `matrix_task_comfort`（monotone×2） | 2 | 8 | 27,620 |

**全部实验累计约 216 次请求 / 728k token。**

## 16. 目前不能声称的结论

1. **不能**声称 LLM 生成器在平均意义上优于确定性规则基线。`monotone`（−4.42）与 `rule`（−3.83）差异 p=0.71；队列族上规则更深（−7.80 对 −4.86）；规则基线 0 token。
2. **不能**声称"提供指标反馈"本身提升了搜索。full vs none 在 n 增大后不显著（p=0.13）；真正起作用的是**目标的表述方式**（monotone），不是指标的到场。
3. **不能**把 RSS 违例当作安全失效结论；判定由声明反应时间主导（0.5 s 时 0 例违例）。
4. **不能**声称 0.5 s 周期优于 1 s：等仿真时长下结果几乎相同，成本翻倍。
5. **不能**声称舒适维度已可用：comfort 任务两次里一次完全停滞，jerk 暴露反而低于 safety 任务。
6. **不能**把结果外推到更多场景族：只有两个双车交互族（前车制动+侧车并入；同车道队列）。
7. 案例数只有 2–3 个、多数条件 n≤3，外部效度与统计功效都有限。
8. **不能**把 RSS 余量当作"策略失误"的度量。可避免性重算显示全部 30 次运行里没有一次不可避免的冲突，峰值必要减速度仅 0.6–2.03 m/s²，说明这些违例是 `BehaviorAgent(normal)` 的常态近距离跟车，而非场景把自车逼到极限。
9. **不能**把"指标反馈有效"归因于模型的推理能力：随机删除指标后差异不显著（p=0.13），真正起作用的是目标表述（monotone，p=0.015）。

## 17. 下一轮要做什么

1. **舒适任务的动作表达**：当前动作空间无法制造反复纵向扰动，导致 comfort 任务失败（jerk 反而更低、1/2 停滞）。需要引入"压迫—释放—再压迫"的多阶段动作（例如允许背景车在给定时刻反复 target 交替），这是让 comfort 维度成立的前提。
2. **提高 n**：主对比（monotone vs full）目前 10 vs 6；interval 与 task 消融只有 2 vs 2。建议每条件 6–8。
3. **横向指标与预测框交叠 TTC**：现在舒适只覆盖纵向，RSS 走廊判据对相邻车道是保守外推。
4. 在 queue_chain 族上补 `online_full` 与 `online_none` 对照，使两族条件齐全。
5. 把"单次最坏发现"作为主指标固定下来，并在论文里同时报告均值口径。

6. **（优先级最高）相对退化基线**：新增"合作型背景车"模式（立即匀速放行），以同案例的合作结果为参照，把目标改成"相对基线退化多少"。这是让指标真正衡量策略失败、消除"让自车冲上去"捷径的唯一可靠办法。
7. 跨模型/跨温度验证以排除提示词过拟合；以及失败请求的续跑（当前一次失败整轮作废）。

## 18. 复现命令

> **环境硬前置（第 8 轮补充，务必先读）**：本仓库必须用 **Python 3.10** 运行
> （`C:\SoftWare\MiniConda\envs\chat_carla\python.exe`）。
> `vendor/carla_1_0/carla.cp310-win_amd64.pyd` 是 cp310 扩展，用默认的 3.12 会直接
> `ImportError: DLL load failed while importing carla`，本文下面所有命令都无法执行。
> 先跑 `python -X utf8 scripts/preflight.py`：它会打印解释器版本、客户端 pyd 的 sha256、
> CARLA 服务端版本与地图名，并把指纹写到 `outputs/environment.json`；版本不对时给出人话提示而非堆栈。


```powershell
# CARLA
C:\SoftWare\Carla-1.0\CarlaUnreal.exe -carla-rpc-port=2100 -quality-level=Low ^
  -windowed -ResX=800 -ResY=600 -ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"

# 案例编译与门控可达性筛选
python -X utf8 campaign.py generate --compile-only --count 4 --families brake_then_merge --seed 7 --out outputs/experiment_cases

# 跑矩阵（断点续跑）
python -X utf8 scripts/experiment_matrix.py --spec specs/matrix_v4.json --out outputs/matrix_v4
python -X utf8 scripts/experiment_matrix.py --spec specs/matrix_v5a.json --out outputs/matrix_v3

# 合并、统计、敏感性
python -X utf8 scripts/pool_matrix.py --matrix outputs/matrix_v2/matrix.json --matrix outputs/matrix_v3/matrix.json --matrix outputs/matrix_v4/matrix.json --exclude-case case_000001 --out outputs/matrix_pooled
python -X utf8 scripts/compare_conditions.py --matrix outputs/matrix_pooled/matrix.json --a online_monotone --b online_full --metric min_rss_margin_m
python -X utf8 scripts/compare_conditions.py --matrix outputs/matrix_pooled/matrix.json --a online_monotone --b online_full --paired
python -X utf8 scripts/show_runs.py --matrix outputs/matrix_pooled/matrix.json
python -X utf8 scripts/rss_sensitivity.py --run 'outputs/matrix_v3/*/case_000002_orig/run_0*' --grid quick
```
