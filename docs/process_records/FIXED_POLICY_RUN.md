# 固定策略批量场景测试：当前实现与运行结果

状态日期：2026-11-13。当前版本已经从“双车追尾参数原型”推进到固定策略下的多类机动车场景批量生成与重放。本阶段不生成行人和非机动车场景。

## 输入和输出

输入为固定的 **CARLA BehaviorAgent（normal 官方默认配置）**、地图 Town10HD_Opt、两条具体直线路线、三类受约束机动车交互和测试预算。BehaviorAgent 源码集合有 SHA-256 指纹，每个案例保存该指纹；策略代码或配置变化后不会静默复用结果。

输出目录为 `outputs/motor_vehicle_llm_final/`：

```text
suite.json                 策略指纹、地图、案例索引和导出状态
map_catalog.json           地图中的具体可重放路线
memory.json                每批执行反馈、分析与下一批策略
experience_index.json      按场景族、参数邻域和可观察结果索引的经验卡片
knowledge_base/            跨任务永久场景知识库，见 ../../KNOWLEDGE_BASE.md
agent_messages.json        LLM 规划/构造/分析/调度原始输出
llm_usage.json             模型调用耗时与 token 用量
cases/<id>/scenario.json   完整具体场景、地图、路线、种子和策略约束
cases/<id>/run.py          可独立执行的 Python 重放入口
cases/<id>/result.json     事实轨迹、事件、有效性、失败标签
cases/<id>/scenario.xosc   静止障碍类可选导出
failure_index.json         通过有效性检查且观察到失败的案例索引
coverage.json              场景族、有效性与失败类别覆盖
report.md                  中文汇总
```

Python 重放命令：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' outputs\fixed_policy_llm_delivery\cases\case_000003\run.py
```

## 机动车最终批次

- 9 个案例：3 个前车急刹、3 个静止车辆、3 个邻车加塞。
- 3 批反馈演化共 12 次 DeepSeek 调用，57,879 tokens；调用 wall time 合计约 102.1 秒。
- 9 个案例均导出 Python 场景包。
- 3 个静止车辆案例额外导出 `.xosc`，通过 OpenSCENARIO 1.0 XSD，并被 CARLA ScenarioRunner v1.0 配置解析器识别为 1 个 ego 和 1 个其他 actor。
- `.xosc` 尚未由 ScenarioRunner 端到端执行；动态前车制动和邻车加塞没有导出 XOSC，状态明确标记为不支持的动态语义。

邻车加塞案例 `case_000006` 在最终批次中发生车辆侧面碰撞。修正“碰撞发生在变道完成前”被误判为无效的问题后，该案例进行了 5 次独立重复执行：5 次均有效并均发生 `collision_with_vehicle`，最小 clearance 约在 `-0.47 m` 到 `-0.24 m` 之间。

注意：把全部 9 个案例按顺序重放时，该加塞案例曾出现一次未碰撞，说明还存在运行顺序或初始化带来的非确定性。后续实验必须重复执行并报告复现率；单次碰撞只记为候选失败。

对应验证证据：`outputs/motor_vehicle_llm_final/case_000006/repeat_validation/summary.json`。

最终生成场景、独立重放和重复验证的综合记录在：

- `outputs/motor_vehicle_llm_final/validated_outcomes.json`
- `outputs/motor_vehicle_llm_final/failure_index_validated.json`
- `outputs/motor_vehicle_llm_final_replay/coverage.json`

最终 9 个案例的 CARLA 视频和九宫格总览位于 `outputs/motor_vehicle_videos_all/`，说明和案例映射见 [VIDEO_INDEX.md](VIDEO_INDEX.md)。

## 三类场景

## 经验复用与检索

每个案例执行后会生成一张轻量经验卡片，按可观察证据分为 `failure_observed`、`near_miss`、`safe_observation` 和 `invalid`。`failure_observed` 只表示单次有效运行观察到失败标签，不等同于稳定失败；稳定性需要通过重复执行单独验证。下一批生成前，系统使用场景族匹配和参数归一化距离检索近邻卡片，并将结果传给规划、构造、分析和调度智能体。检索优先级偏向已观察失败和近失邻域，同时保留安全观测和无效案例作为边界与修复依据。

该模块是确定性的参数近邻检索，不依赖向量数据库或额外嵌入模型。`near_miss` 阈值当前为最小 TTC 不大于 1.5 s 或最小间距代理不大于 3.0 m，这些是本工程的筛选阈值，不是经过实车标定的安全标准。经验卡片用于指导下一轮搜索，不构成自车内部根因或普遍因果证明。

|场景族|外部行为|可观察结果|
|---|---|---|
|`lead_brake`|前车先行驶，主车接近后在设定距离或最迟 4 s 制动|碰撞、最小间距、TTC、进度|
|`stopped_vehicle`|同车道静止车辆|自车跟车制动、避让、碰撞、进度|
|`cut_in`|NPC 在相邻同向车道行驶，主车接近后切入主车车道|车辆碰撞、横向偏移、纵向间距、进度|

## 已修复的问题

1. 早期场景会让红灯打断交互；现在仅对隔离交互固定绿灯，运行结束后恢复全部信号灯状态和天气。
2. 加塞车辆完成变道后继续偏向左车道；现在进入主车车道后减速并保持车道，同时记录横向轨迹。
3. `event_time_s` 混合了外部事件触发和碰撞；现在拆为 `target_event_time_s` 与 `collision_time_s`。
4. 加塞在变道中途碰撞曾被误判为无效；现在“完成变道或中途发生车辆碰撞”都视为有效加塞事件。
5. CARLA editable 安装会绕过项目客户端的 `sys.path`；现在显式加载项目内 `vendor/carla_1_0`。
6. 新启动服务器会先监听端口、后完成 RPC；现在连接建立包含有界重试。
7. 场景包生成目录禁止覆盖；无效运行不进入失败索引。
8. 单次碰撞可能受运行顺序影响；新增 `repeat` 命令统计多次执行的有效率、碰撞率和失败标签。

## 解释边界

- 被测策略是依赖 CARLA 地面真值 actor 状态的规则策略，并非 TransFuser 等感知端到端策略。
- 当前只有三类机动车场景，是预定场景族的具体化与参数演化，不是开放世界中的任意交通行为程序发现。
- 碰撞是测试中可观察的失败，不自动证明自车责任、可避免性或感知/预测/规划内部根因。
- 可运行案例和确认失败案例分开归档；生成器不能保证每个场景都触发失败。
- 路线只在当前地图、CARLA/API 版本和策略指纹匹配时重放。
- CARLA 配套客户端仍报告 `1.0` 与 `1.0-6c726a4a3` 字符串警告；本轮使用的 client、actor、传感器、同步 tick 和 ScenarioRunner 配置解析接口均已实测。

## 为什么暂以 Python 为主产物

CARLA 官方 ScenarioRunner 明确支持 Python 场景和 OpenSCENARIO，但其 OpenSCENARIO 实现是受支持子集。当前动态触发、邻车加塞和外部固定策略在 XOSC 中需要执行器特定的控制器与触发器，若强行导出而不运行验证，会把“XML 合法”误报为“场景等价”。因此：

- 所有案例先交付 `scenario.json + run.py`，保证实际执行语义；
- 静态障碍车额外交付可解析的 `.xosc`；
- 后续可为前车制动和邻车加塞实现 ScenarioRunner 原子行为或自定义控制器，通过端到端执行后再取消“不支持”标记。

## 批量命令

同机会话中，先生成脚本时：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py generate --mode llm --count 30 --batch-size 3 --seed 100
```

数量上限 300，每批最多 12。每批普通会调用 4 次 LLM。CARLA 操作必须串行；当前运行器要求世界中没有既有车辆或行人，结束时销毁自己创建的演员并恢复设置。

重复验证单个机动车案例：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py repeat --case outputs\motor_vehicle_llm_final\cases\case_000006\scenario.json --runs 5
```

重复结果会区分 `stable_failure_at_this_repeat_count`、`flaky_failure` 和 `not_observed_in_repeats`。

健康检查：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py doctor --check-carla
```

完整回归：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -m unittest discover -s tests -v
```
