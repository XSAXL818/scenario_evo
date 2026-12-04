# 周期在线联合决策：实现与验证（2026-11-24）

本轮实现默认 1 s 高层在线联合决策，物理、自车、背景 PID 控制和指标采样保持 0.05 s。输入为已有双背景车测试场景与固定 BehaviorAgent normal，模型在共同前缀完成、三车持续低速的真实节点后接管背景动作；每次依据新的实测状态和最近指标，只决定下一周期操作。最后保存实际决策流为 JSON 场景与依赖本工程的 Python 回放入口。

最新版本完成 8 次真实 DeepSeek 请求、CARLA 执行、录像和无模型回放，59 项测试通过。这证明首版在线路径与证据保存可运行；不是大规模失效发现、频率优越性或论文实验结论。

## 代码与数据路径

- `scenario_evo/performance.py`：逐帧纵向指标、最近窗口/全程/在线阶段统计。
- `scenario_evo/periodic.py`：整数帧周期、当前联合动作白名单、实测交通关系、暂停验证、持续动作与回放状态校验。
- `scenario_evo/periodic_campaign.py`：单案例在线活动、请求留痕、预算、最终场景导出、失败记录。
- `scenario_evo/suite_runtime.py`：接入物理循环与固定策略，保持一个 tick 所有者，逐帧执行与监测。
- `prompts/periodic_interactor.txt`：在线联合交互角色，只修改外部车辆动作，目标是探索指定维度的性能退化。
- `scenario_evo/llm.py`：输出额度/超时与周期推理配置，记录 usage、finish_reason 与返回内容长度。
- `tests/test_periodic.py`：越权/未来时序拒绝、周期边界、暂停冲突、回放偏差、停车后速度渐变、TET 并集与因果 jerk、截断 API 证据、实测前后关系。
- `scripts/audit_periodic_run.py`：从磁盘独立核对模型请求/响应、最终命令、回放、帧冻结和指标连续性；不会调用 CARLA 或 LLM。

输入 `--case` 当前必须是现有 `brake_then_merge` 原始前缀：两辆背景车、背景避碰开启，无 continuation/periodic。固定策略源码 SHA-256 为 `036f83b5a3cb57bfe5a83ed92c245d61756a612fd55b402bc2ff76651d648f08`，运行与回放校验该指纹。自车依旧根据仿真环境闭环驾驶。

每次模型输入保存在 `requests/NNN/input.json`，包括车辆实测位姿/速度、ego 相对投影车距、背景前后关系、当前动作、最近两次决策、最近 1 s/全程/在线阶段的指标、任务目标及剩余仿真时长。输出只允许 `reason` 和全部背景车各一个 `action`，归档在对应 `output.json`。

动作包括 keep（延续）、hold（正常制动保持）、brake（0.2–1）、follow（0.5–7 m/s 速度目标，沿已有编译路径跟进，受背景避碰约束）。不允许模型给 ego 命令、未来延迟/十几秒时间表、代码、换道或新增角色。该首版是在既有汇入完成后接管，尚不是通用交通动作语言。

保持动作不重建 PID；同一 follow 动作可更新目标，速度目标上升/下降分别以 2/3 m/s² 渐变。停车/制动后重新 follow 从实际速度开始，避免沿用停车前的旧目标。此处约束的是目标变化，不保证实际车辆加速度或 jerk 一定满足阈值；hold/brake 使用正常执行器，不瞬间清零速度。背景避碰可进一步限制动作，必须查看实测轨迹和 `npc_guard`，不能把请求目标当实际速度。

## 指标与判定边界

每 0.05 s 获取 CARLA 世界加速度并投影到自车车身纵向。保留原始值；三个当前及过去样本做因果平均，完整窗口之后用相邻滤波加速度差除以 dt 计算 jerk。在线阶段的统计筛选时间范围，滤波仍沿用连续全程信号，不在决策点重置。

安全反馈使用同向路线坐标的投影车身净距 d、投影相对闭合速度 c：前方且横向投影走廊重合时，d>0、c>0.1 m/s 则 TTC=d/c；不闭合记 null/无预测纵向冲突。投影重叠记 TTC=0，不能视为实际碰撞证明。TET 使用左矩形积分 `sum 1[min_TTC <= 1.5 s] * dt`，多车取危险时间并集，最后当前帧不计尚未发生的下一步时间。TTC/TET 来源见[设计文档](METRIC_DRIVEN_ONLINE_PLAN.md)。

参考纵向舒适阈值为加速度 [-4.05, 2.40] m/s²、|jerk|≤4.13 m/s³，借鉴 nuPlan 的经验统计，完整来源见设计文档。输出峰值和超限暴露时长，不声称复现完整 nuPlan 或 CARLA Leaderboard 分数。没有横向舒适、交叉路径 TTC、RSS、红灯/路权完整指标。

实际碰撞由自车/NPC 传感器监测，结束后排空并按有效帧范围过滤。背景互撞或环境碰撞在本模板不是预期交通事件，不能晋升为有效的策略失效证据。独立程序负责事实与数值；LLM 的 reason 只是提案说明。即使补充车距输入，模型仍可能写出不准确的几何描述或因果解释，应依据状态和指标核查，不能将它当数学判定。

在线阶段和前缀分开统计，避免把进入停车节点前的制动指标归因给在线模型。`failure_claim` 保持 null，旧碰撞/越线事件标签也不被舒适超限替换。合理避险同样可能超舒适阈值，需要后续基线、重复与场景上下文才能得出研究结论。

## 运行与回放

在项目根目录，启动独立、空闲、无其他 tick 客户端的 CARLA 世界后执行。项目现有 `.env` 配置 API；日志不记录密钥。

```powershell
$env:CARLA_PORT='2100'
$env:CARLA_TIMEOUT='20'
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -X utf8 campaign.py online `
  --case outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json `
  --out outputs/online_my_run --mode llm --interval 1 --duration 8 `
  --task comfort --max-requests 8 --output-tokens 1024 --reasoning-effort auto --record
```

`--interval` 为 0.5/1/2 s（2/1/0.5 Hz），默认 1 s；duration 默认 8 s，范围 2–30 s、对齐物理步。`--task` 为 safety/comfort/balanced，方向是寻找退化，不是替自车提高分数。`--mode rule` 为不用 LLM 的控制接口联调，不算模型搜索实验。

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -X utf8 `
  outputs/online_my_run/cases/online_case/run.py --out outputs/online_my_run/replay.json
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -X utf8 scripts/audit_periodic_run.py `
  --run outputs/online_my_run --out outputs/online_my_run/audit.json
```

以上新输出路径不能已存在。`scenario.json` 记录地图/路线/种子/策略/指标参数和实际决策帧、状态、联合命令；`run.py` 调用工程运行器回放命令，不调用模型。`result.json` 保存 trace/performance/periodic 与原有事件证据；`manifest.json` 保存完成/失败、预算、提示词指纹和模型配置；`decisions.json` 增量保存已应用记录。案例内容指纹在真实命令全部确定后计算；`pending_scenario.json` 是初始待运行配置，不能当最终案例。

每次决策记录原始观测 `input_hash`，另记录精确归档、四位小数紧凑请求的 `request_hash`；两者口径不同，不应直接比较。记录请求前后 CARLA frame/elapsed_seconds，若有其他客户端推进世界则失败。回放每个周期检查可观察状态：位置≤1.5 m、车速≤0.5 m/s、朝向≤10°、节点时间≤1 s。保存的是命令与可观察状态，不是完整物理内部快照，故不承诺逐位复现。若意外提前终止，完整输出只包含已实际执行的流；回放需要额外未保存决策时会拒绝补全。

默认请求上限 20、观测 token 守卫 60000、每次输出上限 1024、现实时间预算 900 s。计划次数 ceil(duration/interval) 必须先落在请求预算内；每次请求前检查累计已返回 token 和现实剩余时间，HTTP 超时受剩余时间约束。token 守卫不是严格账单上限：当前请求的输入/输出可跨过门槛，缺失 usage 也无法准确计费。现实预算主要约束后续请求，不是整个仿真/编码进程的硬终止计时器。

官方 DeepSeek 紧凑周期请求 `auto` 使用 `reasoning_effort=none`；其他服务不发送此参数。可选 default 保留服务默认、显式 none/low/high/max 仅适用官方 DeepSeek 地址。这不改变原有批量角色请求。依据[官方 Chat Completions 文档](https://api-docs.deepseek.com/api/create-chat-completion/)，推理会占生成 token 配额；截断 finish_reason=length、坏 JSON、越权命令、超时均失败，不自动付费重试、不改用规则冒充模型。失败保留 manifest、usage、已应用决策及 `partial_evidence.json`；未完成活动不是失效结论。

## 实际验证记录

所有活动使用同一原始双车案例、自车策略和专用 CARLA 2100 端口，串行运行；原输出均保留。

- `outputs/periodic_rule_v1/`：4 次规则决策，8.45–11.45 s，无模型调用，真实执行与回放有效、无碰撞；验证基本接管/执行路径。
- `outputs/periodic_llm_v1/`：6 次模型调用、9939 total tokens，六次均 hold。该负例暴露提示词倾向于优化自车舒适性，未形成压力，保留作诊断，随后明确生成器应寻找性能退化。
- `outputs/periodic_llm_v2/`：前两次实际让队列恢复跟进；第三次推理占满 3072 输出 tokens，最终内容为空。活动失败，3 次请求共 10045 tokens，已应用两次与部分轨迹保留。随后为周期请求加入显式推理配置和截断诊断。
- `outputs/periodic_llm_v3/`：8 次请求、14803 tokens，8.50–15.50 s，执行和回放有效/无碰撞；模型根据自车从静止转为运动及新的 jerk 指标调整目标。但理由中存在不准确车距描述，随后增加明确的实测相对车距和背景前后关系。
- `outputs/periodic_llm_v4/`：最终版本，8 次请求、17545 tokens；仿真决策时刻为 8.55、9.55、10.55、11.55、12.55、13.55、14.55、15.55 s。现实活动约 32.06 s，其中 API 请求约 9.82 s，前缀+在线仿真 16.55 s。

本轮合计 25 次真实模型请求、52332 total tokens，包括 v2 失败请求；所有回放不调用模型。单位测试内模拟传输不计真实调用。

最终运行中，前两次维持前车制动、调整汇入车低速目标；10.55 s 读取队列仍未释放的实测状态后让前车恢复低速跟进；之后按新速度、车距与舒适指标保持或调整两车目标。此过程不是人工预排的未来事件链。它说明每轮确实获得新反馈并输出动作，尚不能单凭 reason 证明指标输入提高了搜索性能，需要后续无反馈/不同周期的等预算对照。

最新在线阶段自车实际前进 5.659 m；无模型回放前进 5.633 m，两次均 valid=true、全车无碰撞、failure_labels=[]。核验 8 次请求指纹与输出/实际执行/回放动作完全一致；每次模型等待期间仿真 frame/time 均不变。8 个回放决策点最大位置差 0.0886 m、速度差 0.2669 m/s、朝向差 0.3276°、节点时间差 0 s，均在声明容差内。[机器核验](../../outputs/periodic_llm_v4/audit.json)。

在线阶段实测 TTC 最小值 6.139 s，危险暴露 0 s；纵向加速度范围 [-3.522,4.023] m/s²，|jerk| 峰值 50.551 m/s³，加速度/jerk 超参考阈值时间分别 0.60/1.40 s。回放 |jerk| 峰值 73.680 m/s³、暴露 1.75 s。位置轨迹接近不意味着导数指标稳定，当前滤波和离散控制下存在峰值波动；后续应检查信号、滤波敏感性和重复统计，不能把这一例直接写作稳定的舒适性失效结果。

本次 `npc_guard.intervention_steps=330` 是全程逐车每帧干预记录数，并非 330 个唯一物理帧。防护明显影响合流车实际跟进，说明目标动作仍受执行边界约束；测试不能以 LLM 目标速度推断已实现的危险性。

录像含共同前缀和在线段，共约 16.6 s、10 fps：[最终视频](../../outputs/periodic_llm_v4/video/online_case.mp4)，[实际结果](../../outputs/periodic_llm_v4/cases/online_case/result.json)，[最终场景](../../outputs/periodic_llm_v4/cases/online_case/scenario.json)，[回放入口](../../outputs/periodic_llm_v4/cases/online_case/run.py)。

## v3 控制与时钟修订（2026-11-25）

重复回放失败已定位为两处离散放大，不是单纯浮点差异；完整证据与实测数据见 [复现性问题记录](REPRODUCIBILITY_V3.md)。

- **防撞守卫**：v2 在 `speed > limited + 0.1` 时把 PID 输出整体替换为 `brake=0.85, throttle=0`。8.6 mm 的位置差即可把它从"完全接管"翻成"完全不接管"，一帧内造成 0.85 制动对 0.60 油门的差别。v3 改为连续律 `guard = 0.85 * min(1, overshoot / 0.25)`。
- **决策时钟**：v2 的决策时刻相对"本次运行停稳门控首次满足的帧"计算，门控抖动 1–2 帧即让整条序列平移（实测每条决策 `time_delta_s` 恒为 0.1）。v3 下真实运行把分叉吸附到 `interval_s` 网格，回放按案例保存的 `reference_state.time_s` 绝对对齐；停稳门控降级为被检验的前置条件，写入 `gate_stopped_at_scheduled_start`。
- **停稳门控**：v3 加迟滞（进入 0.35、保持 0.5），避免一帧噪声把 1 s 驻留清零导致门控整整跳 1 s。v2 传 `leave_speed=None` 时与旧实现逐位一致，历史案例不受影响。
- **录像配置**：RGB 相机会改变物理结果（同一配置 t=8.0 自车位置差 0.55 m），因此回放必须与原运行同录像配置；`repeat_online` 已修正。

v3 配置由 `campaign.py online` 默认生成，`schema` 为 `carla-periodic-control-v3`，`runtime_semantics` 为 `multi-vehicle-events-v2.5-periodic-v3`。历史 v1/v2 案例仍按原路径重放。

首次 v3 真实模型运行：

- `outputs/periodic_llm_v5_v3/`：8 次请求、22,251 total tokens；决策时刻 9.00、10.00、…、16.00 s，正好落在网格上。`valid=true`，全车无碰撞，最小 TTC 20.153 s，危险暴露 0 s。在线阶段纵向加速度 [-3.475, 4.023] m/s²，|jerk| 峰值 73.429 m/s³、p95 36.320、RMS 16.869，jerk 超参考阈值 3.90 s（共 8 s）。属于"安全但舒适性退化"，不是零指标停滞场景。录像：[online_case.mp4](../../outputs/periodic_llm_v5_v3/video/online_case.mp4)。

复现性实测（同一服务器实例、均不录像，原始 + 3 次回放）：t ≤ 2.5 s 逐位一致；t = 3.0 s 起出现 2e-4 分叉并单调放大，t = 5.0 s 速度离散 0.478 m/s；停稳位置离散 0.369 m。该量级已与 0.5 m/s 容差同阶，来源为 UE Chaos 浮点噪声被固定自车策略内部阈值判定放大。**结论是不放宽容差**，审计应报告实测离散度；3 次回放中 1 次全部通过。

CARLA 建议以最低画质并打开确定性开关启动（`-ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"`，详见交接摘要第 12 节）；该开关可让无相机运行逐位一致，但不保证带相机运行也逐位一致，且不要加 `-log`。

## 失效判据与停滞检测（2026-11-25）

此前 `performance.py` 只给原始量，`failure_claim` 恒为 None，"失效"的判定留给读者，模型也拿不到梯度。现已补齐（详见 [失效判据记录](FAILURE_CRITERIA.md)）：

- **RSS 纵向安全余量**：按 arXiv:1708.06374 §3.1/§3.3 实现 `d_safe` 与 `margin = gap - d_safe`，参数 `RSS_V1` 写入案例 `periodic.rss` 并回填 `safety.rss_assumptions`。前车速度由实测 `closing_speed_mps` 反推；无自车速度时记 `null`，不填零。注意 RSS 是同车道跟驰模型，走廊判据对相邻车道部分重叠属于保守外推。
- **五级严重度**：`none < comfort < safety_envelope < safety_critical < collision`，`criteria_hits` 逐条给出 value/threshold/comparison/fired/source，可只用 trace 复算。
- **停滞检测**：`no_test_pressure = 自车进度 < 1.0 m 且 运动样本比例 <= 0.05`，进度未知时返回 `null`。结论写入结果与 `validity.no_test_pressure`。
- 观测 `metrics` 新增 `criteria` 与 `stagnation`，提示词同步说明；单测增至 82 项。

A/B 实测（1 Hz、`--task safety`、各 8 请求，唯一差别是是否带新字段）：无信号那次自车 **8 s 完全未动、指标全零**（进度 0.00 m）；带信号那次进度 9.58 m、min RSS 余量 **-0.932 m**、jerk 暴露 4.70 s，severity `safety_envelope`，且模型理由直接引用 `无测试压力`、`moving_fraction`、`rss_margin`。说明判据被当作搜索梯度使用。

决策频率对比（等请求预算 8 次）：0.5 s 周期覆盖 4.0 s（进度 3.63 m、min RSS -2.091 m），1 s 周期覆盖 8.0 s（进度 9.58 m、min RSS -0.932 m）。两者都产出可测退化，**没有"越密越好"的证据**，频率应按需抓住的拐点时间选择。

## 当前边界与后续

已实现首版周期能力；仍仅复用现有双背景车模板，在线阶段从实际停车节点开始，前缀按原事件执行。每周期一个联合交互角色，原有四角色批量框架保留；知识库既不是此入口必要输入，也未自动接入新证据晋升。未接通场景第 0 秒全程在线、周期 BFS、全局多目标场景调度或新的路口/多车族。

下一步应先检查舒适信号与防护干预、做同案例少量重复/0.5/1/2 s 联调，再扩展可执行车辆交互与阶段反馈。不能把增大动作波动、增加车辆数量或模型更长理由当作方法创新已验证。论文实验和新场景族按 [计划](METRIC_DRIVEN_ONLINE_PLAN.md) 继续推进。
