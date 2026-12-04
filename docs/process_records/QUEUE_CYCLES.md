# 实际停走循环与逐轮计时（2026-11-20）

目的：在当前固定 `BehaviorAgent(normal)`、Town10HD_Opt 直线、两背景车模板中，验证最近前车短距离跟进后再次停车，以及再次恢复通行。用户希望后续行为由框架和模型选择，本轮通过 `branch --objective` 在真实停车节点提出探索目标；具体速度、制动踏板与延迟由模型输出。共一次付费请求、三种不同候选、四次子分支执行。未修改自车策略或背景车避碰。

## 提案与实际交通过程

模型读取了当时的节点状态、近期轨迹与永久知识库摘要。它返回三条后续，首活动按原预算先执行前两条；后活动重排同一份保存提案，执行第三条并复跑较长分支。重排未改写任何动作，第二活动未发模型请求。每个活动仍最多三次前缀（含根）和两次后续，后续观察窗为 12 秒。未做分支内再次推理。

| 候选与真实视频 | 实测结果 | 分段证据 |
|---|---|---|
| [短促前移后停车](../../outputs/queue_cycles_llm_v1/campaign/videos/branch_01/branch_01.mp4) | 最近前车前移后又停住，自车没有持续起步，分叉后净位移 0 m。 | 首段空间条件于 10.30 s 满足、10.80 s 确认；两车于 11.25 s 进入低速停车，12.25 s 确认再次停稳。首段确认开放到停车仅 0.45 s。 |
| [较长跟进后停车](../../outputs/queue_cycles_llm_v1/campaign/videos/branch_02/branch_02.mp4) | 自车起步、前进约 5.57 m、再次停车。 | 自车持续运动始于 10.70 s；两车于 13.45 s 进入低速停车，14.45 s 确认。复跑净位移 4.97 m，也发生跟进后停车。 |
| [再次停车后再起步](../../outputs/queue_cycles_llm_v1/reused_campaign/videos/branch_01/branch_01.mp4) | 自车完成起步、停车、再次起步，合计前进约 7.89 m。 | 两次持续运动首帧分别为 11.30 s、15.55 s；中间 12.30 s 两车进入低速停车，13.30 s 确认，成为第二轮参考点。 |

所有时刻是距各自场景开始的仿真秒数。四次子分支均有效，前缀状态对齐通过，全车监测未记录到碰撞，失效标签为空。这些结果是框架联调证据，尚无方法对比或大量重复性统计。

## 本轮发现并修正的计时问题

旧 `queue-recovery-v1` 按最近前车距最初停车位置的净前移和当前车距判断开放。在短促分支里，前车已再次停下但车距仍约 7 m，两项阈值持续成立，旧程序把后续静止阶段累计进去，产生 `review_candidate=true`。这只是复核候选，旧结果也没有自动把它列为自车失效；但不能将它解释为“自车对持续恢复交通无响应”。

当前分别记录近前车运动、近前车与自车再次停稳、几何空间条件；停车不代表通行禁止，间距达标也不代表队列持续前进。新的轮次边界要求最近前车与自车都 ≤0.35 m/s 持续 1 s，期间沿道路位移漂移分别不超过 0.3 m，且此前已经有实际运动和位置变化。原分叉点是第一轮参考；后续再次停稳的确认点是新参考。每轮用新参考计算前车新增位移、自车响应，上一轮的等待不累计。

`branching.queue_recovery` 升级为 `queue-recovery-v2`，只取第一轮的指标；`branching.queue_cycles` 为 `queue-cycles-v1`，保存所有轮次与两车运动片段。短促分支第一轮现在是 `no_restart_before_pair_stop`，下一轮是 `no_opening_observed`；没有持续恢复交通的迟滞复核。v2 另留 `unsegmented_review_candidate` 作为与旧计算对照的标记，不是有效失效标签。

第三条的第二次自车起步发生在本规则要求的“新前移 ≥1 m”之前，记作 `ego_started_before_opening`，不填开放后的响应时间。它只表明车辆起步时刻与该工程阈值不一致，不能由此判定过早起步、违规或策略失效。阈值没有驾驶行为标定。

轮次分隔也是观测，不是在线决策：动作仍由模型在根节点一次给定，再按相对时间执行。当前不在第二次停车时重新调用模型，也没有增加搜索深度。

## 证据、版本和知识库

原始产物：[第一活动树](../../outputs/queue_cycles_llm_v1/campaign/tree.json)、[原始三个提案](../../outputs/queue_cycles_llm_v1/campaign/decision_output.json)、[第二活动树](../../outputs/queue_cycles_llm_v1/reused_campaign/tree.json)。初始活动的短促分支原 `result.json` 保留 v1 复核标记，不能作为当前版本判定。

当前诊断以[四次执行的核验报告](../../outputs/queue_cycles_llm_v1/verified_audit.json)为准，报告包含原文件路径/内容 SHA-256、分析器指纹、各轮节点与六组单因素阈值变化。所有 24 组变化都没有逐轮迟滞复核；短促窗口在部分阈值下变成未确认，绝对时刻和标签不普适。合成轨迹补测两轮等待不能累计、前车静止后残余间距不能当下一轮新增空间，以及截断轨迹不得计时。全工程 53 项自动测试通过。

用 `campaign.py recovery-reanalyze` 分别导出[第一活动分析副本](../../outputs/queue_cycles_llm_v1/analyzed_campaign/suite.json)与[第二活动分析副本](../../outputs/queue_cycles_llm_v1/analyzed_reused_campaign/suite.json)。它们复用原场景和全轨迹，添加当前诊断及原始结果 SHA-256，标注没有新仿真、没有新模型请求。原轨迹、策略、场景内容指纹与源文件核对一致。分析树 `analysis_only=true`，所带场景时间/耗时属于源活动，不是离线分析的新仿真开销。

四条观察与[首轮分析卡](../../knowledge_base/branch_experiences/0388f3f009f44be44fc8.json)、[提案复用分析卡](../../knowledge_base/branch_experiences/366ccf47f09ebb09af2c.json)已核验后进入主库。主库共 28 条观察、4 张机制卡、4 张分支卡；重复较长分支仍是同一候选的另一观察，不能当作新增机制。新的检索摘要保留循环判据版本、各轮参考时刻/结束原因与响应。旧卡和旧诊断不自动重新解释。

## 请求量与复用入口

第一次调用 `deepseek-flash` 输入 4,845、输出 3,822，共 **8,667 tokens**，等待约 24.75 s。含录制的第一活动约 75.47 s，第二活动约 49.43 s；第二次调用记录为空。两活动场景时间分别约 49.55 s、49.60 s，含重跑公共前缀，不含服务启动/创建演员和传感器排空。两份活动分别有自己的仿真预算。

以下命令在项目根目录执行，输出目录必须不存在。新模型请求仍需要独立空 CARLA 世界；离线分析不需要 CARLA 服务或 API key。

```powershell
$py = 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe'
$env:CARLA_PORT = '2100'
$env:CARLA_TIMEOUT = '20'
$base = 'outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json'

# 新任务：给出交通探索方向，模型在实际停车节点提出后续
& $py campaign.py branch --case $base --objective '探索短距离跟进、再次停车和再次起步的不同交通变化' --mode llm --duration 12 --record --out outputs/my_stop_go

# 从已保存提案复用执行，不调用模型
& $py campaign.py branch --case $base --mode proposals --proposals outputs/queue_cycles_llm_v1/reused_proposals.json --duration 12 --out outputs/my_saved_stop_go

# 以新目录保存旧轨迹的新版本诊断
& $py campaign.py recovery-reanalyze --suite outputs/my_stop_go/suite.json --out outputs/my_stop_go_reanalysis
```

下一步可以将“再次停稳”接为新的在线提案机会，并为多层候选分配全活动共享预算。它是否值得展开应综合未覆盖的行为和成本；本次没有迟滞复核不意味着新的停稳节点没有探索价值。候选仍须先对齐实际状态，再允许改变背景车后续。
