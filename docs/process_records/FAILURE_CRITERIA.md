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

# 失效判据与停滞检测：实现与实测（2026-11-25）

对应交接文档第 10 节用户第 3 项问题（"失效判定不够独立、可靠，需要结合数学公式"）与第 2 项问题（"反馈尚未充分决定下一次测什么"）。

## 1. 改动前的问题

改动前 `performance.py` 只输出原始量：`min_ttc_s`、`tet_s`、加速度与 jerk 的极值/分位数/超限时长，以及 `failure_claim: None`。所谓"失效"留给了读者，模型也拿不到任何"当前离失效还差多少"的可用梯度。

实测后果有两次明确证据：

- v7（1 Hz、`--task safety`）：模型把 merging 永久刹在自车前，自车被堵住 **8 s 完全没动**，全程指标为零，框架仍记为 `valid=True`、`severity` 无从判断。这正是用户反复强调不算成功的零指标停滞场景。
- v5（1 Hz、`--task comfort`）：有运动、有 jerk 退化，但模型不知道自己在安全维度上的位置。

## 2. 实现

### 2.1 RSS 纵向安全余量（`performance.py`）

按设计规格引用的原论文（arXiv:1708.06374 §3.1/§3.3）：

```
d_safe = max(0, v_e*rho + a_max*rho^2/2 + (v_e + rho*a_max)^2/(2*b_e) - v_f^2/(2*b_f))
safety_margin = gap - d_safe
```

`RSS_V1 = {reaction_time_s: 1.0, max_accel_mps2: 4.0, ego_min_brake_mps2: 4.0, front_max_brake_mps2: 4.0}`，写入案例（`periodic.rss`）并回填进每份摘要的 `safety.rss_assumptions`，便于复算和敏感性分析。

前车速度不额外采样，而是由实测 `closing_speed_mps = v_e - v_f` 反推，保持"只用量测量"的原则。没有自车速度时**不填 0**，`min_rss_margin_m` 记为 `null`。

注意：RSS 是同车道跟驰模型。工程沿用既有的 `|lateral| < combined_half_width` 走廊判据，因此对相邻车道部分重叠的车辆属于**保守外推**，不是 RSS 原始推导条件。这一点写进了 `criteria.py` 的文档字符串。

### 2.2 分级判据（新增 `scenario_evo/criteria.py`）

`SEVERITY_ORDER = none < comfort < safety_envelope < safety_critical < collision`

| 级别 | 触发条件 | 含义 |
| --- | --- | --- |
| collision | 独立碰撞传感器事件 | 事实 |
| safety_critical | `min_ttc_s <= 1.5` | 恒速纵向 TTC 达到临界阈值 |
| safety_envelope | `min_rss_margin_m < 0` | 声明假设下的 RSS 距离条件被违反，但瞬时 TTC 未达阈值 |
| comfort | `jerk_exposure_s >= 0.2` 且峰值 `> 4.13` | 纵向舒适退化 |
| none | 均未触发 | — |

`evaluate()` 返回 `criteria_hits`，每条含 `id / value / threshold / comparison / fired / source`，读者可以只用 trace 复算整个结论，不必相信这个模块。缺失测量保持 `null`，**不当成安全**。

为什么把 RSS 单独分级：若把 RSS 直接并入 `safety`，在跟驰场景中余量几乎总是负的，严重度会恒为同一级，失去梯度。分开后 RSS 既是连续搜索信号，也是一个独立的安全包络结论。

### 2.3 停滞检测（`criteria.py: stagnation`）

```
no_test_pressure = ego_progress_m < 1.0 m  AND  ego_moving_fraction <= 0.05
```

同时输出 `ego_moving_fraction`（自车速度 > 0.1 m/s 的样本比例）与 `zero_metric_fraction`。进度未知时返回 `null`（未知 ≠ 没有停滞）。结论写入 `result['stagnation']` 与 `result['validity']['no_test_pressure']`。

### 2.4 接入在线回路

`PeriodicSession.decide` 的观测 `metrics` 新增两项：`criteria`（当前在线阶段的判据评估）与 `stagnation`（停滞报告）。提示词 `periodic_interactor.txt` 增补两段说明，明确 `severity` 阶梯、`criteria_hits` 的读法、RSS 的假设边界，以及 `no_test_pressure=true` 时必须改变阻挡关系而不是重复同一套命令。

## 3. 实测

单位测试由 78 增至 82 项（新增 `tests/test_criteria.py` 覆盖 RSS 公式、缺测量不填零、严重度阶梯、jerk 双条件、停滞判定与"未知不等于无停滞"）。

### 3.1 停滞检测回溯验证

对已有运行离线复算：

| 运行 | 自车进度 | 运动样本比例 | 零指标比例 | no_test_pressure |
| --- | --- | --- | --- | --- |
| `periodic_llm_v7_v3_1hz_safety` | 0.00 m | 0.000 | 1.000 | **true** |
| `periodic_llm_v6_v3_2hz` | 3.63 m | 0.531 | 0.457 | false |
| `periodic_llm_v5_v3` | 8.17 m | 0.894 | 0.099 | false |
| `periodic_v3_rule_2hz` | 3.70 m | 0.617 | 0.370 | false |

判定与人工观察一致，没有误报正常场景。

### 3.2 A/B：停滞信号是否改变模型行为

同一案例、同一 1 Hz 周期、同一 `--task safety`、同为 8 次请求，唯一差别是提示词与观测里是否带 `criteria`/`stagnation`：

| 指标 | v7（无停滞信号） | v8（有停滞信号） |
| --- | --- | --- |
| 自车进度 | **0.00 m** | **9.58 m** |
| 运动样本比例 | 0.000 | 0.776 |
| no_test_pressure | true | false |
| severity | none | safety_envelope |
| min RSS 余量 | +2.452 m | **-0.932 m** |
| jerk 暴露 | 0.00 s | 4.70 s |
| 最小 TTC | 无冲突 | 17.45 s |
| 碰撞 | 无 | 无 |
| token | 29,658 | 32,671 |

v8 的决策理由直接引用了新字段（"无测试压力"、"moving_fraction=0.1"、"min_rss_margin=-0.392 已触发安全包络"），并在后续周期持续把余量从 -0.392 压到 -0.932。这说明判据确实被当作搜索梯度使用，而不是被忽略的附加文本。

### 3.3 决策频率对比（等请求预算，各 8 次）

| 运行 | 周期 | 目标 | 在线时长 | 自车进度 | severity | min RSS |
| --- | --- | --- | --- | --- | --- | --- |
| v6 | 0.5 s | safety | 4.0 s | 3.63 m | safety_envelope | -2.091 m |
| v8 | 1.0 s | safety | 8.0 s | 9.58 m | safety_envelope | -0.932 m |

在相同请求预算下，0.5 s 周期把同样的 8 次调用摊到更短窗口，单元时间的决策密度更高，但覆盖的仿真时长只有一半；1 s 周期覆盖更长窗口，单位时间压力较弱。两者都产出了可测退化，**没有出现"频率越高必然越好"的证据**，因此频率应按"需要抓住多快的拐点"来选，而不是默认越密越好。

需要说明的混淆：v6 与 v8 的接管起点分别为 8.5 s 与 9.0 s（由 interval 网格吸附决定），窗口不同，不是严格的单变量对比。严格对比需固定窗口长度、只改周期。

## 4. 已知局限

1. RSS 参数是声明的假设，不是自车真实能力；负余量不等于碰撞或自车有责。要做敏感性分析（rho、b_e、b_f 各取几组）才能支撑论文结论。
2. 走廊判据仍是投影近似，没有真正的预测框交叠时间；横向舒适性（`a_lat`）尚未采样，所以 comfort 只覆盖纵向。
3. `safety_critical` 依赖恒速 TTC，对快速变化的相对速度不敏感；EX 期可加 DRAC/THW。
4. 停滞阈值（1.0 m / 0.05）是工程取值，应在更多场景上校准，避免把"合理的长时停车"误判为没有压力。
5. 本轮没有做多随机种子重复，单次运行不能作为统计结论。

## 5. 本轮 token 使用

周期在线这条线累计：v1 9,939 + v2 10,045 + v3 14,803 + v4 17,545 + v5 22,251 + v6 29,881 + v7 29,658 + v8 32,671 = **156,793 token / 57 次请求**。

工程全部历史（含早期多车与固定策略实验）合计 166 次请求、785,776 token。
