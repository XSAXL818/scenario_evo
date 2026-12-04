# 过程记录

这里集中保存工程演进、框架设计、联调过程和阶段性结果记录。根目录的 [README.md](../../README.md) 是项目使用入口；永久场景知识库说明保留在 [KNOWLEDGE_BASE.md](../../KNOWLEDGE_BASE.md)。

| 文档 | 内容 |
|---|---|
| [FIXED_POLICY_RUN.md](FIXED_POLICY_RUN.md) | 固定自车策略下的机动车批量场景运行记录 |
| [FRAMEWORK_V2.md](FRAMEWORK_V2.md) | 当前框架图和长期知识库接入关系 |
| [FRAMEWORK.md](FRAMEWORK.md) | 早期双车原型框架，保留作历史记录 |
| [INTEGRATION.md](INTEGRATION.md) | CARLA、DeepSeek 和 Laya 联调过程 |
| [TARGET_SCOPE.md](TARGET_SCOPE.md) | 研究目标、场景格式和范围边界 |
| [VIDEO_INDEX.md](VIDEO_INDEX.md) | 场景视频和案例映射 |
| [MULTI_VEHICLE_V1.md](MULTI_VEHICLE_V1.md) | 双背景车状态依赖交互实现、真实仿真与重放证据；JSON + Python 产出决定 |
| [MULTI_VEHICLE_LLM_LOOP.md](MULTI_VEHICLE_LLM_LOOP.md) | 真实 DeepSeek 两批反馈闭环、路径跟踪修复、输入快照与复验 |
| [NPC_COLLISION_AND_REACHABILITY.md](NPC_COLLISION_AND_REACHABILITY.md) | 背景互撞确认、统计口径更正、NPC 避碰、触发诊断与新 LLM 复验 |
| [INTERACTION_PATTERN_KNOWLEDGE.md](INTERACTION_PATTERN_KNOWLEDGE.md) | 预置交互模式、运行经验总结与规划/在线调度检索的设计边界 |
| [ONLINE_BRANCH_SEARCH.md](ONLINE_BRANCH_SEARCH.md) | 固定自车、真实停车节点三提案两执行、视频、重放误差与历史分支检索 |
| [QUEUE_RECOVERY.md](QUEUE_RECOVERY.md) | 最近前车腾出空间与自车持续起步的判据，六条历史轨迹、两条新增 CARLA 对照和阈值敏感性 |
| [QUEUE_CYCLES.md](QUEUE_CYCLES.md) | 在线模型生成停走后续、三种实际行为与复跑、再次停稳后计时重置、带来源的重新分析 |
| [METRIC_DRIVEN_ONLINE_PLAN.md](METRIC_DRIVEN_ONLINE_PLAN.md) | 2026-11-24 主线调整：决策频率、多维评价公式/来源、知识库降为辅助与场景扩展顺序；周期与纵向指标首版已实现 |
| [PERIODIC_ONLINE.md](PERIODIC_ONLINE.md) | 周期决策代码与命令、真实 8 次 LLM 决策/录像/回放、失败记录、预算和指标稳定性边界 |

后续探索方向（含自适应探索强度/“疯狂因子”构想）记录在 [TARGET_SCOPE.md](TARGET_SCOPE.md)。

2026-11-20 主线确认：**面向固定自车策略，通过经验检索和仿真反馈，持续生成、调整多车交互关系，探索不同类型的策略失误。** 当日已推进首个双背景车状态依赖模板，并将正式产出统一为 JSON + Python；多车广泛场景仍按阶段扩展，优先探索交互关系。

新增的工程过程记录统一放在本目录；运行产生的 `result.json`、`report.md` 和视频仍保存在对应的 `outputs/<run>/` 目录中。
