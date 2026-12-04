# 在同一个停车节点探索不同后续（2026-11-20）

固定同一份 CARLA `BehaviorAgent(normal)`、Town10HD_Opt、路线与两个背景车。前车制动、侧车汇入后，运行器观察到两个事件都已完成、三辆车速度均不超过 0.35 m/s 并持续 1 秒，且无已知碰撞；到达这个节点才暂停同步 tick，请在线提案角色给出 3 个后续。首次实测节点在 8.55 秒。种子卡给模型提供思路，代码没有规定必须恢复通行。

## 从录像看两条分支

两段均为实际 CARLA 录像，18.6 秒、10 fps。前约 8.55 秒是共同的交通过程；后 10 秒观察同一自车的响应。下表的位移是沿路线从各自分叉点到观察结束的净前进距离。

| 模型提案 | 首次录制 | 独立启动服务后，用案例 `run.py` 重放 | 解释 |
|---|---:|---:|---|
| [两辆背景车继续排队](../../outputs/online_branch_llm_v1/videos/branch_01/branch_01.mp4) | 0.00 m | [0.00 m](../../outputs/online_branch_llm_v1/replay_branch_01.json) | 前方仍受阻，自车保持停车。 |
| [前车起步，汇入车随后跟进](../../outputs/online_branch_llm_v1/videos/branch_02/branch_02.mp4) | 16.62 m | [18.00 m](../../outputs/online_branch_llm_v1/replay_branch_02.json) | 前车先恢复行驶，0.9 秒后汇入车开始跟进；实际控制受车距和避碰约束，自车也随后向前。 |
| 前车低速移动，中间车继续等待 | 未执行 | 未执行 | 候选通过校验，因每节点最多执行两条而暂缓。没有结果，不记作安全或失效。 |

首跑及两个独立重放都完成了目标交互，全车碰撞传感器未记录到碰撞，失效标签为空。两次独立重放分别在 8.75 秒、8.50 秒进入节点；相对原始参考节点，全车最大水平位置偏差分别为 0.223 m、0.473 m。这里复现了“停住 / 跟进”两种响应，不能说轨迹完全一致，也不能证明自车策略安全。

## 一次搜索实际做了什么

1. `branch` 读取已有双背景车 `scenario.json`。原事件决定共同前缀；停车节点由 CARLA 观测触发。`generate` 的批间四角色与这里的在线提案是两个入口。
2. 在线角色收到观测状态、近期轨迹、角色/能力与知识先验。允许的动作为保持停车、制动及带避碰的巡航/跟车；模型不能修改自车、道路、出生点或避碰参数。`cruise` 与 `follow` 目前共用一个控制器。动作开始、达到运动条件、被替换或结束均留痕；达到低速不等于自动松开刹车。
3. 对候选做字段、动作权限、时序冲突和执行命令去重检查。按模型返回顺序挑前两个合格候选，未实现基于风险或信息增益的排序。每条从初始状态重跑前缀；参考节点位置、速度、朝向、时刻容差分别为 1.5 m、0.5 m/s、10°、1 s。不对齐即停止该条后续，不用放宽容差挽救结果。只比较可观测状态，没有复制模拟器内部快照。
4. 每条保存 `scenario.json + run.py`、`result.json`，可选 MP4，并关联分支树。`scenario.json` 固化模型当次选择，故重放不需要模型。模型只在公共根节点决策一次；分支中的 0.9 秒延迟就是它返回的命令，后续控制及避碰逐帧执行。当前是**一层有预算的分支**，还没有分支内再决策或完整 BFS。

首轮只请求一次 `deepseek-flash`：[使用记录](../../outputs/online_branch_llm_v1/llm_usage.json)为 24,321 输入 + 3,740 输出 = **28,061 tokens**，模型等待 40.30 秒。含录制的活动耗时 159.69 秒，不含服务启动；场景时间合计约 46 秒。预算最多重跑 3 次前缀（含根）、2 次后续，该例合计不超过 68 秒场景时间，不含创建演员/传感器排空；没有设置现实耗时硬上限。这是一次测量，不能用于推断大规模搜索耗时。

原始证据：[模型输入](../../outputs/online_branch_llm_v1/decision_input.json)、[原始三个提案](../../outputs/online_branch_llm_v1/decision_output.json)、[节点状态](../../outputs/online_branch_llm_v1/fork_state.json)、[选择与结果树](../../outputs/online_branch_llm_v1/tree.json)。首轮旧格式在重放分支也写了 `simulation_paused_during_llm=true`，该字段不能当作调用次数；后续已修正，次数以 `llm_usage.json` 为准。原始树报告的场景时间按最后一条轨迹统计，根节点捕获比最后轨迹晚一个 0.05 秒步长；新版本按实际帧计时，历史产物保留原样。

## 下一次搜索怎样用到以前的经验

主库已核对两条观察 `obs_2410da94ea00d45c80a8`、`obs_970a234e81101786c239`；两份归档的场景与结果均和首跑原文件逐字节一致。[历史分支卡](../../knowledge_base/branch_experiences/f093540accbe352689c9.json)保存全部三个提案、选择理由与两个实测结果。分支树另存于知识库，按忽略 `wall_time_s` 的规范 JSON 哈希核验，复制知识库到别处无需旧机器的绝对路径。

检索区分两类知识：**模式种子**可启发交通发展方向；**历史分支对照**只在策略、地图、场景族、角色 ID 和完成事件 ID 匹配时返回。后者只把通过有效性与节点对齐检查的子节点作为实测后续；暂缓候选单列。两类都不构成可迁移的失效结论。若在新地图或不同策略开展测试，可以利用普通机制卡作启发，不能把旧分支的数值直接拿来评价新自车。

另做了一次不付费的真实 CARLA 接线验证：复制主库到隔离目录，读取上次的提案文件，在新运行的[决策输入](../../outputs/branch_retrieval_audit_v1/campaign/decision_input.json)中查到了上一张卡的两个实测结果和一个未执行候选。再次执行结果为 0.00 m 和 15.66 m，均有效且无全车碰撞；[调用记录](../../outputs/branch_retrieval_audit_v1/campaign/llm_usage.json)为空，[活动树](../../outputs/branch_retrieval_audit_v1/campaign/tree.json)及新卡指纹核验通过。主库没有重复加入这两条审计观察。该验证证明历史经验进了输入，不证明模型采用这些经验后生成质量更高。

为控制请求体积，当前提案输入保留节点快照，将历史约 2 秒抽至最多 6 个时间点，观察只发送有来源 ID 的摘要。原始全轨迹仍在结果中。首轮和上述离线审计的输入按同一种 UTF-8 JSON 序列化分别约 59.9 KB、9.3 KB；第二次没有模型账单，不据此声称实测 token 节省率。

工程回归：`python -m unittest discover -s tests -q` 共 45 项通过，包括同一仿真步的动作冲突/去重、前缀状态偏差与分支证据指纹检查；这些测试与上面的真实 CARLA 运行分别记录。

## 复用命令

在项目根目录、正确的独立空世界就绪后执行。运行器会核对地图和自车策略。`--out` 使用新路径，避免覆盖证据。

```powershell
$py = 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe'
$env:CARLA_PORT = '2100'
$env:CARLA_TIMEOUT = '20'
$base = 'outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json'

# 从最终案例重放：不发模型请求，输出放在案例旁的时间戳文件
& $py outputs/online_branch_llm_v1/cases/branch_02/run.py
# 重用已保存的三个提案，再跑一层选择：不发模型请求
& $py campaign.py branch --case $base --mode proposals --proposals outputs/online_branch_llm_v1/decision_output.json --out outputs/branch_from_saved_inputs
# 新建一次在线提案并录制：到达节点后才请求模型
& $py campaign.py branch --case $base --mode llm --duration 10 --record --out outputs/branch_new_online
```

下一步优先补**何时有资格评价自车起步**：量出自车前方可通行空间何时持续恢复，再记录从这个时刻到自车实际起步的延迟。前车开始动并不意味着自车已经有空间。先在现有轨迹上验证该判据，再决定是否把“道路已释放、仍在等待”升级成新的在线决策节点，以及是否值得为它分配第二层仿真预算。
