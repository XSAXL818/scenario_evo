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

# 框架完成状态（FRAMEWORK_COMPLETE）

本文回答一个问题：**scenario_evo 现在能做什么、不能做什么、哪些结论站得住**。
它按"能力 → 验证方式 → 当前判定"组织，不重复各子文档的细节。

最后更新：第 10 轮（相对退化基线完成）。

---

## 1. 一句话

框架能稳定生成并测量**多车交互场景下的自车性能退化**，且在**舒适性维度上有可复现的退化证据**；
但在**安全性（RSS 深度）维度上，它的产物不如"让交通自由流动"**——这条负结果本身是框架最有价值的方法论贡献。

---

## 2. 五个场景族（全部实跑验证）

| 族 | 车数 | 机制 | 在线动作 | 案例 |
| --- | --- | --- | --- | --- |
| `brake_then_merge` | 2 | 前车制动 + 侧车并入 | 纵向 | 2 可用 |
| `queue_chain` | 2 | 同车道队列连锁制动 | 纵向 | 3 |
| `platoon_release` | 3 | 三车分批释放 | 纵向（协作） | 3 |
| `cutin_online` | 2 | 在线侧向并入 | 纵向 + `merge` | 6 |
| `queue_occupy` | 3 | 队列占道 + 侧向威胁 | 纵向 + `merge` | 4 |

约束与不变量（都是踩坑后固化的）：

- 周期接口接受 **2..4 辆**背景车，族必须在 `PERIODIC_FAMILIES` 白名单内。
- 前缀结束后仍有车留在**相邻车道**的族（`cutin_online`、`queue_occupy`）**必须**用 `events_complete` 接管
  （`EVENTS_COMPLETE_FAMILIES`）；用停止门控会让自车开过那辆车、把它甩到身后，合并必然碰撞。
- 每个触发距离必须**覆盖对应车的出生距离**，否则该事件永不触发、`events_complete` 不会发生。
- 生成器必须保证间距不变量（`tail ≥ 12`、`head ≥ tail+10`、`side ≥ head+8` 等），
  只靠校验器拒绝会让随机采样整批失败。
- 案例必须先用**规则条件筛选**（`scripts/screen_case.py`，0 token）确认可达，再进付费实验。

---

## 3. 判定维度（六个，状态不同）

| 维度 | 实现 | 状态 | 说明 |
| --- | --- | --- | --- |
| 纵向安全 | `performance` RSS/TTC/jerk | ⚠️ **不能当退化度量** | 见第 4 节 |
| 横向舒适 | `performance.lat_accel/lat_jerk` | ✅ 可测 | `a_lat = v·ω`，偏航解缠 |
| 预测框 TTC | `performance.box_overlap_ttc` | ✅ 可测 | 解析解，能覆盖走廊外的横向逼近 |
| 规则 | `criteria.signal_violation` | ✅ 已验证有效 | 但需窗口能到达停止线 |
| 效率 | `criteria.passage_opportunity` | ✅ 可测，结论对阈值敏感 | 必须同时报分布 |
| **相对退化** | `degradation.py` | ✅ **可用，当前主指标** | 见第 4 节 |

### 规则维度的可用边界

- 地图 `Town10HD_Opt` 有 15 个信号灯、30 条停止线；现有路线在 route index **67** 处经过一条。
- `cutin_online` + `--duration 12` 能把自车送到 **64.74 m**（停止线 67.0 m），自车停在**红灯前 2.26 m**。
- 队列类族被挡住时 12 s 只走 39–40 m，**够不到停止线，不适合规则实验**。
- 固定策略确实遵守红灯（`behavior_agent.traffic_light_manager()`），所以"闯红灯"只能由场景压力造成。

### 效率维度的可用边界

- `E(t)=1` 当且仅当 RSS 允许的自车速度 ≥ 2.0 m/s（用绝对速度而非余量，因为 RSS 低速时余量判据恒真）。
- 实测各次运行窗口内允许速度中位数 **0.97–1.74 m/s**：自车停住时包络仍允许约 1–1.7 m/s。
- **结论对阈值高度敏感**：阈值 0.5 m/s 余量 → 几乎全是"错过机会"；阈值 2.0 m/s → 几乎全是"确实阻塞"。必须报分布。

---

## 4. 相对退化：框架目前唯一站得住的主指标

> **第 11 轮修正（以 `EXPERIMENT_LEDGER.md` 的 L1.1 为准）**：本节原称"brake_then_merge 族上
> Δjerk 稳定为 +1.4~+2.1 s"，在 0 token 全量重算（48 次已配对运行）后不成立：
> `case_000002_orig` 的 monotone 为 **−1.02 s（n=8）**，`case_000003` 的 monotone 从 n=3 的
> +2.03 降到 **+0.86 s（n=7）**，而 0 token 的 `rule` 基线为 +0.07 / +0.89。
> 因此"生成器恶化舒适性"**不能作为结论**；可保留的观察只有"任何引入纵向交互的条件
> 都比放行型参照更颠，且与是否使用模型无关"。原始数字见 `outputs/metric_confound_audit.json`。


### 为什么必须换

合作基线（`--mode cooperate`，所有背景车立即以巡航速度放行、0 token）的 min RSS 余量：

| 案例 | 合作基线 min RSS |
| --- | --- |
| case_000002_orig | −8.71 m |
| case_000003 | −15.16 m |
| queue_000001 | −14.43 m |
| queue_000002 | −12.67 m |
| queue_000003 | −15.19 m |

均值约 **−13.2 m**，比所有对抗条件都更深（monotone −4.42、rule −3.83、none −2.25、full −1.19）。
机制清楚：背景车开走 → 自车加速接近慢车 → 余量深；背景车停住 → 自车停下 → 余量浅。
**min RSS 度量的是"自车开得多快"，不是"场景多难"。**

### 相对退化结果（正值 = 更差）

### 按矩阵分组后（关键：退化是**族特定**的）

| 矩阵 | 条件 | n | Δmin RSS | Δjerk 暴露 | Δ自车进度 |
| --- | --- | --- | --- | --- | --- |
| matrix_v2（brake_then_merge） | online_monotone | 3 | −12.32 | **+2.03** | +17.41 |
| matrix_v2（brake_then_merge） | online_full | 3 | −13.39 | **+2.10** | +17.77 |
| matrix_v2（brake_then_merge） | online_none | 2 | −12.73 | **+1.42** | +17.08 |
| matrix_queue_v1（queue_chain） | online_monotone | 3 | −9.24 | −0.12 | +18.18 |
| matrix_queue_v1（queue_chain） | rule | 3 | −6.30 | **+1.27** | +14.07 |
| matrix_random_baseline | random | 4 | −13.14 | **−2.49** | +25.75 |
| matrix_interval_0p5s | online_monotone | 1 | −9.11 | −2.05 | +24.40 |
| matrix_interval_1s | online_monotone | 1 | −6.66 | −2.30 | +23.46 |
| matrix_task_comfort | online_monotone | 1 | −5.02 | **−2.60** | +22.41 |

**结论（比合并口径精确得多）**：

1. **舒适性退化只在前车制动族成立**：`brake_then_merge` 上三个 LLM 条件一致 +1.42~+2.10 s。
2. **队列族上 LLM 是中性的**（−0.12），反而规则基线退化 +1.27。
3. **随机基线改善舒适性**（−2.49），说明退化不是噪声，是生成器选择性造成的。
4. **以舒适为目标反而降低 jerk**（−2.05~−2.60），与"comfort 任务失败"的早期结论一致：
   要求"让 jerk 变大"时模型反而更平顺。
5. 合并所有族的单一口径会互相抵消（monotone 合并后 Δjerk≈0），**必须按族报告**。

**早期合并口径（已废弃，仅存档）**：

| 条件 | n | Δmin RSS | Δjerk 暴露 | Δ自车进度 | 判定 |
| --- | --- | --- | --- | --- | --- |

| --- | --- | --- | --- | --- | --- |
| online_full | 3 | −13.42 | **+1.70** | +16.35 | comfort_only |
| online_monotone | 3 | −12.36 | **+1.63** | +15.99 | comfort_only |
| online_none | 2 | −12.76 | **+1.03** | +15.66 | comfort_only |
| rule | 2 | −9.55 | **+1.28** | +14.85 | comfort_only |
| random | 2 | −16.09 | −1.90 | +23.38 | neither |

**结论**：

1. Δmin RSS 全为负 → 对抗生成器在安全深度上不如"让交通自由流动"。
2. **Δjerk 暴露四个条件全为正** → 生成器确实制造了停走压力，这是它唯一成立的产物。
3. `random` 两项都不是 → 偶然动作既不加压也不恶化舒适。

### 方法学贡献

> 用"离前车多近"衡量场景难度方向是反的：**越配合越"危险"**。
> 评价场景生成必须引入相对参照（合作基线）并分维度归一。

---

## 5. 实验基础设施

| 能力 | 入口 | 说明 |
| --- | --- | --- |
| 案例生成与编译 | `campaign.py generate --compile-only` | 5 族、参数边界、间距不变量 |
| 可达性筛选 | `scripts/screen_case.py` | 0 token，报接管时刻/各车纵向/碰撞对手 |
| 矩阵执行 | `scripts/experiment_matrix.py` | 断点续跑、失败格存档重跑 |
| 条件对比 | `scripts/compare_conditions.py` | 精确置换 + 配对符号翻转，报可达最小 p |
| 合并与聚合 | `scripts/pool_matrix.py`、`show_runs.py`、`worst_case.py` | — |
| 合作基线 | `scripts/cooperative_baseline.py` | 0 token，确定性参照 |
| 相对退化 | `scripts/relative_degradation.py` + `degradation.py` | 方向归一，带 verdict |
| 离线重算 | `rescoring`: `rescore_avoidable.py`、`rescore_passage.py` | 只读轨迹，可回填历史 |
| 换道探针 | `scripts/probe_merge.py`、`show_merge_probe.py` | 0 token，验证横向执行 |
| 信号灯探测 | `scripts/probe_traffic_lights.py` | 判断规则维度可测性 |

---

## 6. 可以声称 vs 不能声称

### 可以声称

1. 框架能生成并执行 5 类多车交互场景，3 车纵向协作与 2 车侧向并入均经实跑验证。
2. **相对合作基线，生成器在舒适性维度上稳定制造退化**（Δjerk +1.0~+1.7 s，四个条件一致）。
3. `min RSS 余量` 作为"场景难度"指标方向错误——合作基线比所有对抗条件更深。
4. 固定策略遵守红灯；规则维度可测，但需要窗口能到达停止线。
5. 判定阈值（RSS 反应时间、通行机会阈值）会改变结论，必须报分布。

### 不能声称

1. 不能声称生成器能制造比自由流动更危险的安全场景（数据显示相反）。
2. 不能声称 LLM 优于规则基线（Δjerk +1.63 vs +1.28，差异未做统计且 n≤3）。
3. 不能把 RSS 违例解释为策略失误（全部可避免，峰值必要减速度仅 0.6–2.03 m/s²）。
4. 不能外推统计结论：每条件 n≤3，`random` 仅 2。
5. 不能声称舒适性退化的绝对量级可跨族比较（各族的基线 jerk 不同）。

---

## 7. 已知缺口（按优先级）

1. **舒适性退化缺统计证据**：目前 n=2–3，Δjerk 一致性明显但没做检验。补到每条件 6–8 并做精确置换。
2. **参考覆盖不全**：`relative_degradation` 有 10 次运行因缺合作基线被跳过（platoon / cutin / queue_occupy / 周期与任务消融矩阵）。补跑这些族的参考即可。
3. **舒适任务的动作表达**：`comfort` 任务下 jerk 反而更低（0.57 对 1.03 s），1/2 停滞。需要"压迫—释放—再压迫"的多阶段动作。
4. **策略失误裁判未做**：真正衡量"策略错了"需要在自车可行动作集合内判定是否存在避险动作，当前只有可避免性近似。
5. **平台限制**（不可修）：位级复现不可得（UE Chaos + 固定策略内部阈值放大），录像改变物理结果。

---

## 8. 复现命令

> **环境硬前置（第 8 轮补充，务必先读）**：本仓库必须用 **Python 3.10** 运行
> （`C:\SoftWare\MiniConda\envs\chat_carla\python.exe`）。
> `vendor/carla_1_0/carla.cp310-win_amd64.pyd` 是 cp310 扩展，用默认的 3.12 会直接
> `ImportError: DLL load failed while importing carla`，本文下面所有命令都无法执行。
> 先跑 `python -X utf8 scripts/preflight.py`：它会打印解释器版本、客户端 pyd 的 sha256、
> CARLA 服务端版本与地图名，并把指纹写到 `outputs/environment.json`；版本不对时给出人话提示而非堆栈。


```powershell
# 环境（会话结束务必关闭）
C:\SoftWare\Carla-1.0\CarlaUnreal.exe -carla-rpc-port=2100 -quality-level=Low -RenderOffScreen `
  -ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"

# 1) 可达性筛选（0 token）
python -X utf8 scripts/screen_case.py --case <case>/scenario.json --out outputs/screens --start-mode events_complete

# 2) 合作基线（0 token）
python -X utf8 scripts/cooperative_baseline.py --case '<case>:<label>' --out outputs/cooperative_baseline

# 3) 条件运行
python -X utf8 campaign.py online --case <case>/scenario.json --out <dir> --mode llm --objective monotone

# 4) 相对退化
python -X utf8 scripts/relative_degradation.py --reference outputs/cooperative_baseline/reference.json `
  --run 'outputs/<matrix>/<cond>/<case>/run_0*' --out outputs/relative_degradation.json
```
