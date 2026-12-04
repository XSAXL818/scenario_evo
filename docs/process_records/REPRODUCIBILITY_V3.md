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

# 周期回放可复现性：定位、修复与实测（v3）

本文记录交接文档第 9 节遗留的"重复回放速度漂移来源未定位"的结论，以及据此做出的框架改动和平台层实测。

## 1. 原假设不完整

交接文档把漂移归因于"同步步进的浮点差异、子步进或 BehaviorAgent 内部状态"。逐帧比对后确认，浮点差异只是起点，真正把漂移放大到超出容差的是两处**离散阈值**。

### 放大器 A：防撞守卫的硬阈值（已修复）

v2 实现（`suite_runtime.py`）：

```python
control = controllers[aid].run_step(limited_speed * 3.6, target_wp)
if blocker and state["speed_mps"] > limited_speed + 0.1:
    control.throttle = 0.0
    control.brake = max(control.brake, 0.85)
```

`outputs/periodic_control_v2_rule` 的原始运行与 `replay_01` 逐帧对比结果：

| 时刻 | 原始 | 回放 | 说明 |
| --- | --- | --- | --- |
| t ≤ 5.00 | 位置、速度、命令全部逐位相同 | 同左 | 前缀无决策，物理一致 |
| t = 5.05 | merging 速度 4.0883，净距 7.1045 m | merging 速度 3.7806，净距 7.1131 m | 8.6 mm 位置差 |
| t = 5.05 | 4.0883 > 3.9125 → 守卫触发，`brake=0.85` | 3.7806 < 3.9181 → 守卫不触发，PID 给 `throttle=0.60` | **同一帧内控制律整体改变** |

即：8.6 mm 的位置差把守卫从"完全接管"翻成"完全不接管"，一帧内产生 0.85 制动对 0.60 油门的差别。这是"小差异 → 大差异"的第一个放大器。

### 放大器 B：决策时钟锚定在门控帧（已修复）

决策偏移按 `round((t - fork_state['time_s']) / dt)` 计算，而 `fork_state['time_s']` 是**本次运行**停稳门控首次满足的帧。门控判据是速度阈值越界事件，1–2 帧抖动会让整条决策序列平移。

`partial_00` 证据：每条决策记录的 `time_delta_s` 恒为 **0.1**（2 帧）。

回放决策落在 8.6 / 9.6 / 10.6 / 11.6 / 12.6，而保存的参考状态在 8.7 / 9.7 / 10.7 / 11.7 / 12.7。由于自车在 10.45 s 后正在以约 4 m/s² 加速，2 帧错位直接产生约 0.35 m/s 的速度差——正是交接文档记录的"偏离参考约 0.34–0.40 m/s"。

## 2. 框架改动（`carla-periodic-control-v3`）

旧写入产物保持可读，新增 schema 隔离：

- `GUARD_V3 = {'mode':'continuous_escalation','max_brake':0.85,'full_brake_overshoot_mps':0.25}`
  守卫制动改为连续律 `guard = 0.85 * min(1, overshoot / 0.25)`，在与安全限速相等处为 0，0.25 m/s 超速处满制动，无跳变。
- `SCHEDULE_V3 = {'live_fork':'interval_grid','replay_clock':'reference_time'}`
  - 真实运行：分叉时刻向前吸附到 `interval_s` 网格，两次运行的门控抖动只要落在同一网格内，决策时刻完全相同。
  - 回放：决策时刻按案例保存的 `reference_state.time_s + k * interval_s` 绝对对齐；停稳门控降级为"被检验的前置条件"（结果写入 `gate_stopped_at_scheduled_start`），不再参与调度。
- `GATE_V3 = {'dwell_s':1.0,'enter_speed_mps':0.35,'leave_speed_mps':0.5}`
  `StopGate` 增加迟滞：进入用 0.35，保持用 0.5。v2 用单一 0.35 阈值，一帧噪声就越界并把 1 s 驻留清零，门控时间会整整跳 1 s。v2 传 `leave_speed=None` 时行为与旧实现完全一致，历史案例不受影响。
- 结果新增 `decision_clock`、`scheduled_start_s`、`gate_stopped_at_first_decision` 字段。
- `runtime_semantics` 升为 `multi-vehicle-events-v2.5-periodic-v3`。

实测 v3 规则运行决策时刻为 9.00 / 10.00 / … / 16.00，正好落在网格上。

### 录像配置必须对齐

带 RGB 相机与不带相机的运行轨迹不同（实测同一配置 t=8.0 时自车位置差 0.55 m）。`repeat_online` 此前用无录像的回放对比有录像的原运行，属于配置错配。现已改为按原运行的录像配置回放，并在审计里记录 `original_recorded_video`。

## 3. 平台层实测

### 3.1 服务器确定性开关

启动参数加入 UE 的 Chaos 确定性开关后，两次**不带相机**的运行 221 帧逐位一致：

```
C:\SoftWare\Carla-1.0\CarlaUnreal.exe -carla-rpc-port=2100 -quality-level=Low ^
  -windowed -ResX=800 -ResY=600 -ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"
```

注意：
- 该开关**不能保证**逐位复现。带相机的两次运行仍在 t=0.55 出现 5.36e-08 的分叉。
- 只能用 `-ExecCmds` 传入；UE 的 Shipping 版本不写日志文件，无法从日志确认 cvar 是否被接受，只能靠实测判定。
- `-log` 会让该 CARLA 构建启动后退出，不要使用。

### 3.2 四次运行的离散度

`outputs/periodic_v3_norec_rule`（同一服务器实例、均不录像）原始运行 + 3 次回放：

| 时刻 | 速度最小值 | 速度最大值 | 速度离散度 | 位置离散度 |
| --- | --- | --- | --- | --- |
| t = 0.5–2.5 | 一致 | 一致 | 0.0000 | 0.0000 |
| t = 3.0 | 7.2000 | 7.2002 | 0.0002 | 0.0000 |
| t = 3.5 | 7.3786 | 7.3917 | 0.0131 | 0.0044 |
| t = 4.5 | 7.2006 | 7.3855 | 0.1849 | 0.0465 |
| t = 5.0 | 5.8064 | 6.2840 | **0.4776** | 0.1365 |
| t = 6.0（已停稳） | — | — | 0.0001 | **0.3669** |

解读：
- t ≤ 2.5 s 逐位一致，说明初始化、生成与低速段都是可复现的。
- t = 3.0 s 起出现 2e-4 分叉并单调放大到 0.48 m/s。量级远超 float32 噪声（约 7e-7），说明中间存在**离散判定被翻转**。
- 该场景的 t≈3.0 s 正是自车由巡航转入制动、并触发背景车事件的时刻。这些判定都是"连续量跨阈值 → 布尔翻转 → 行为整体改变"，与放大器 A 同构。
- 停车位置离散 0.37 m。

### 3.3 结论

- 0.5 m/s 的速度容差在本场景已处于**噪声量级**。3 次回放中只有 1 次全部通过。
- v3 消掉了两处**可修**的放大器（守卫跳变、时钟错位），剩余分叉来自 UE 物理的浮点噪声与被测固定策略内部的阈值判定。后者按课题设定不可改动（自车策略是被测对象）。
- 因此**不放宽容差**。审计应把实测离散度作为证据报告出来，而不是把 `needs_review` 当成"框架错误"。

## 4. 背景车相撞问题的回答

交接文档第 10 节记录"视频中背景车直接相撞，此问题尚未回答"。核对结果：

- 全部已保存运行的 `background_collision_events` 均为空，包括 `periodic_llm_v1..v4`、`periodic_rule_v1`、`periodic_control_v2_rule`、v3 各次运行。
- 两辆背景车的最小**投影净距**为 2.853–2.887 m；最小**中心距**为 7.776–7.878 m。车长约 5 m，因此从未接触。
- `periodic_llm_v4` 视频抽帧 t=10.60 s 与 t=16.10 s：两辆红色背景车在自车前方，前后清晰分离。

结论：数据上不存在背景车相撞。"看似相撞"来自两车并入同一车道后前后跟停，间距约 2.9 m，在俯视广角画面里显得贴近。若用户指的是别的视频，需要指明目录后另行核对。

## 5. 新增工具

- `scripts/analyze_replay_divergence.py`：定位原始运行与回放的首个命令分叉、首个自车分叉，并按时间窗打印详细状态。
- `scripts/compare_traces.py`：逐帧比较两次运行，输出首个分叉帧与指定时刻的位置/速度差。
- `scripts/multi_run_dispersion.py`：把一批运行在指定时刻的速度/位置离散度列成表，用于论文里的可复现性测量。

三个脚本都只读、不连接 CARLA、不调用模型。

## 6. 单测

单元测试由 63 项增至 66 项，新增：

- 守卫连续律在 0.099 / 0.101 两点之间不跳变、单调、饱和到 0.85；
- 迟滞门控在 0.35–0.5 之间的抖动不会重置驻留，且 v2 默认行为不变；
- `PeriodicSession.schedule_time` 取参考时刻而非分叉时刻。

运行命令：`python -X utf8 -m unittest discover -s tests -q`，66 项通过。
