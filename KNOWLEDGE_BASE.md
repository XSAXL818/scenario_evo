# 永久场景知识库

**2026-11-24 定位调整：** 先完善周期在线决策、多维指标反馈和场景覆盖，永久知识库作为可选辅助，效果与迁移实验后置。已存证据保留，当前代码检索行为尚未修改；见[调整方案](docs/process_records/METRIC_DRIVEN_ONLINE_PLAN.md)。

**当前主库：28 条观察、4 张机制卡、4 张分支卡。** [停走循环](docs/process_records/QUEUE_CYCLES.md)新增四次执行的分段分析（三个不同候选、其中一个复跑）。[首轮卡](knowledge_base/branch_experiences/0388f3f009f44be44fc8.json)与[复用提案卡](knowledge_base/branch_experiences/366ccf47f09ebb09af2c.json)保存逐轮参考点、结束原因和响应；检索摘要包含 `queue_cycles`。四次执行并非四种失效机制。新诊断来源于原轨迹的独立分析副本，原结果和旧卡保持当时版本。下文统计为先前阶段记录。

[排队恢复对照](docs/process_records/QUEUE_RECOVERY.md)新增两条真实执行观察和[一张分支卡](knowledge_base/branch_experiences/b5a510f972b89f481ecd.json)。主库现在有 **24 条观察、4 张机制卡、2 张分支卡**。新卡在 `outcomes[].branching.queue_recovery` 保存空间释放时刻、自车起步时刻、响应时间与观察条件；后续节点检索会收到带版本的状态与时间差。过去没有此字段的卡保留原样。迟滞复核候选不会自动变成失效标签。

知识库区分**预置模式、实测观察和历史分支对照**。[停车—汇入—恢复行驶种子卡](knowledge_base/interaction_patterns/queue_stop_merge_restart_seed.json)仍标为未验证。`branch` 会读取匹配的模式、合格观察，以及相同地图、策略指纹、事件和角色下的历史分支摘要；`generate` 不自动读取这些分支卡。模型可以沿用停车对照，也可以提出别的后续。运行结果不会自动归纳为通用模式。见[实际检索与重放证据](docs/process_records/ONLINE_BRANCH_SEARCH.md)。

8 条旧多车记录仅监测 ego，已保留并标注 `evidence_review.generation_eligible=false`，不参与默认观察检索与机制统计。新版本有全车碰撞监测。首轮分支后，主库共 **22 条观察、4 张机制卡**；其中 5 条多车观察可检索（含无效构造经验），另有 1 张记录三个提案和两个结果的分支卡。见[背景碰撞核查](docs/process_records/NPC_COLLISION_AND_REACHABILITY.md)。

当前 campaign 的 `memory.json` 和 `experience_index.json` 只服务一次搜索任务。永久知识库位于 `knowledge_base/`，保存单背景车及首个双背景车模板的观察。跨策略/地图仅提供检索先验，迁移有效性必须重新验证。

2026-11-20 确认的研究主线是：**面向固定自车策略，通过经验检索和仿真反馈，持续生成、调整多车交互关系，探索不同类型的策略失误。** 观察卡新增 `interaction`，保存 actors、events、event_status、事件日志和每车指标；当前检索仍按场景族/机制等字段筛选，尚未实现交互图相似性搜索。有意协同、日常行为叠加与拥堵等交通状态均在长期目标范围内。

```text
observations/     具体 CARLA 执行观察，包含场景、策略、地图和结果证据
interaction_patterns/  供 branch 检索的预置模式；当前一张未验证种子卡
branch_experiences/    停车节点提案、选择理由、实测结果；保留未执行提案的身份
branch_trees/          按指纹保存的已完成分支树，移动知识库后仍可核验
mechanisms/       抽象交互机制卡，不复制旧地图坐标或旧策略结论
artifacts/        导入时复制的 scenario.json 和 result.json，保证证据可追溯
index.json        知识库索引和来源 suite 记录
```

单次观察默认状态为 `candidate`；同上下文重复观察为 `repeated`；跨策略或跨地图上下文出现相同机制时自动标记为 `corroborated`。`reusable` 必须人工确认，不能由一次碰撞自动晋级。

上述自动状态是旧单车库的粗粒度实现，多个不同案例不等于同一案例复验，`corroborated` 也不能作为失败可迁移的证据。新多车机制保持 `candidate`；复验结果暂保存在 outputs 下，不自动晋级。人工状态新增变更历史，后续 ingest 保留人工状态；`retired` 默认不进入检索。按地图/策略查询会逐条筛选观察。

本次导入 `outputs/multi_vehicle_smoke_v3/suite.json` 的 4 个候选（1 个完成交互、3 个未触发），得到第 4 张机制卡。未触发记录是有效性修复经验，不是失败证据。生成时写入 `knowledge_snapshot.json` 及其指纹；ingest 仍需显式执行。

后续真实 LLM 闭环新增导入 `outputs/multi_vehicle_llm_v2/suite.json` 的 4 条观察，累计 17 条。任务输入按场景族筛选并留存快照；第二批也检索本次前批经验卡。执行器诊断轮 `multi_vehicle_llm_v1` 未导入，避免将路径偏离混入正常模板经验。当前没有交互图相似检索或知识库效果的对比实验。

导入和检索：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py kb ingest --suite outputs\motor_vehicle_llm_final\suite.json
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py kb search --family cut_in
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py kb search --status corroborated
```

也可以用 `--kb D:\CARLA_KnowledgeBase` 指定独立知识库目录。人工确认机制可复用后：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py kb promote --mechanism-id single_npc_cut_in_v1 --status reusable
```

知识库经验不能直接复制到新任务。新任务必须根据当前地图重新选择出生点和路线，根据当前自车策略重新编译并重新执行。旧记录提供的是交互机制、参数先验和适用条件，不证明新策略在新地图上一定失败，也不证明某个内部软件根因。

