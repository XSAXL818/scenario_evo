# 失效机制反馈驱动的多智能体协同场景自进化：最小工程

**2026-11-24 已接通周期在线决策：** 新入口 `campaign.py online` 在现有双背景车前缀的真实停车节点后，每隔 1 s 仿真时间调用一次 LLM；物理、自车、背景车控制及指标采样保持 0.05 s。模型读取实测状态、车距、最近安全/纵向舒适指标，只决定下一周期联合动作，保存实际决策流供无模型回放。最新真实 DeepSeek 运行完成 8 次决策、录像与回放，59 项测试通过。[代码、命令、指标与验证限制](docs/process_records/PERIODIC_ONLINE.md)。效率/路权完整评分、新场景族及多层探索仍待扩展；[设计与公式依据](docs/process_records/METRIC_DRIVEN_ONLINE_PLAN.md)。

**新增实际停走循环（2026-11-20）：** 模型在停车节点一次提出短促前移、较长跟进后停车、再次停车后再起步三个后续；三个候选均完成真实 CARLA 执行，较长分支另复跑一次。运行器新增 `branching.queue_cycles`，实际近前车与自车再次停稳后重置参考位置。首次指标升级到 `queue-recovery-v2`，避免把上一轮腾出的空间累计进下一轮等待。详见[停走循环与计时修正](docs/process_records/QUEUE_CYCLES.md)。

**排队后的自车起步可以量化了。** 现在分支结果中的 `branching.queue_recovery` 从最近前车的实际位移与车距判断空间是否持续恢复，再测量自车起步时间。新 CARLA 对照中，远端前车前进 11.10 m、中间车没有腾出空间，自车未动，没有被标成迟滞。历史轨迹可用 `campaign.py recovery-audit` 离线复算；[判据、视频与适用范围](docs/process_records/QUEUE_RECOVERY.md)。

**当前可运行：在同一个停车节点生成多种后续。** `campaign.py branch` 让固定 BehaviorAgent 先驶入前车制动、侧车汇入的场景；三车持续低速后暂停同步仿真，由 LLM 提出 3 个后续，校验后最多运行 2 个。导出的 `scenario.json + run.py` 不用模型即可重放。在第一个真实案例中，继续排队和恢复通行分别让自车在 10 秒内前进 0.00 米和 16.62 米。见 [运行、两段视频与重放记录](docs/process_records/ONLINE_BRANCH_SEARCH.md)。

> **碰撞监测更正（2026-11-20）：** 旧多车结果 `collision=false` 仅表示自车未记录到碰撞；用户指出的背景车互撞已重放确认。现已补全 NPC 碰撞监测、背景车间避碰和触发诊断；最新真实 LLM 案例录制与 3 次复验均完成交互且全车无碰撞。见 [核查与修复记录](docs/process_records/NPC_COLLISION_AND_REACHABILITY.md)。下述旧统计不代表全场无碰撞。

> **2026-11-20 当前版本：** 正式产出为 **JSON 场景 + Python 重放入口**。在三类单背景车之外，新增前车制动后、侧车根据自车状态切入的双背景车模板，已完成真实 CARLA 执行、3 次重复验证和录像。详见 [多车实现与验证记录](docs/process_records/MULTI_VEHICLE_V1.md)。历史 OpenSCENARIO 结果保留，新流程不再导出 XOSC。

**真实 LLM 闭环已联调：** [MULTI_VEHICLE_LLM_LOOP.md](docs/process_records/MULTI_VEHICLE_LLM_LOOP.md)。修复背景车路口路径偏离后，真实 DeepSeek 以 2 批生成 4 个候选，3 个完成交互、1 个无效，未观察到碰撞；第二批实际接收上一批记忆、经验检索与调度建议。该结果验证闭环连接，不是方法优越性实验。

研究题目暂定：**失效机制反馈驱动的多智能体协同自动驾驶测试场景自进化生成方法**。

**2026-11-20 历史主线：面向固定自车策略，通过经验检索和仿真反馈，持续生成、调整多车交互关系，探索不同类型的策略失误。** 当前重点以 2026-11-24 多维指标和周期决策调整为准。

LLM 多智能体负责场景规划、构造、分析和调度；场景中的背景车辆则承担不同交通角色。研究重点是车辆行为之间的时空关系、状态触发与事件依赖，覆盖有意协同、日常驾驶行为叠加，以及拥堵启停、汇入等交通状态演化。车辆数量由所需交互角色决定，不作为单独追求的目标。

这是可运行的研究原型。当前支持固定 BehaviorAgent 下的三类单背景车和一个双背景车模板。`generate` 调整模板参数；`branch` 在真实停车节点组合后续背景车动作，并关联永久知识库中的既有观察；`online` 在停车节点后按周期重新观测、决策与执行。更多车辆、任意交互图与多层搜索尚未完成 CARLA 验证。研究范围见 [TARGET_SCOPE.md](docs/process_records/TARGET_SCOPE.md)。

[当前框架图 v2](docs/process_records/FRAMEWORK_V2.md) · [早期框架图 v1（历史原型）](docs/process_records/FRAMEWORK.md) · [目标与格式依据](docs/process_records/TARGET_SCOPE.md)

永久场景知识库说明见 [KNOWLEDGE_BASE.md](KNOWLEDGE_BASE.md)。它独立于单次 campaign 的 `memory.json`，保存可追溯的场景观察和抽象交互机制，供后续更换自车策略或地图时检索参考。

## 最新联调

已使用 `C:\SoftWare\Carla-1.0`、DeepSeek 实际 API 和本地 Laya GPU 权重联调。最新状态及结果见 [INTEGRATION.md](docs/process_records/INTEGRATION.md)。以下“已运行与待验证”为最初交付时的记录，当前状态以联调记录为准。

批量场景入口为 `campaign.py`，不会沿用下面早期追尾示例中“修改主车反应时间”的做法。当前固定策略场景结果以 [FIXED_POLICY_RUN.md](docs/process_records/FIXED_POLICY_RUN.md) 为准。

## 周期在线决策（新增入口）

需要独立、空闲、无其他 tick 客户端的 CARLA 世界，以及既有 `.env` API 配置。在项目根目录执行：

```powershell
$env:CARLA_PORT='2100'
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -X utf8 campaign.py online `
  --case outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json `
  --out outputs/online_my_run --mode llm --interval 1 --duration 8 --task comfort --record
```

输出目录须尚不存在。`--interval` 可选 0.5、1、2 秒；`--task` 可选 safety、comfort、balanced。官方 DeepSeek 的紧凑周期请求默认关闭额外推理，其他服务保持默认；`--reasoning-effort default` 可保留服务默认配置。此选项不改变原有 `generate` 请求。`--mode rule` 是不调用模型的控制联调基线。

导出的 `cases/online_case/scenario.json` 包含实际状态、决策帧和命令；`run.py` 重放这些命令，不再次生成动作。最新可查看 [运行证据](outputs/periodic_llm_v4/audit.json)、[视频](outputs/periodic_llm_v4/video/online_case.mp4)。轨迹通过容差检查不等于逐位复现；本次 jerk 峰值仍有波动，当前不能据此宣布独立的策略失效或完整平台评分。

## 固定策略批量测试

启动独立空 CARLA 世界后：

```powershell
# 检查项目内 CARLA 客户端、运行依赖和固定策略指纹
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py doctor --check-carla

# 真实 LLM，9 个案例，每批 3 个，共 3 批反馈演化
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py generate --mode llm --count 9 --batch-size 3 --seed 100

# 不调用 LLM 的结构与执行回归
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py generate --mode mock --count 3 --batch-size 3 --seed 100
```

默认产物在 `outputs/suite_时间戳/`；也可用 `--out` 指定一个尚不存在的新目录。所有案例均可从 `cases/<id>/run.py` 独立重放。

双背景车入口（`mock` 仅表示不用 LLM，仍会运行真实 CARLA）：

```powershell
$env:CARLA_PORT='2100'
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py generate --mode mock --families brake_then_merge --count 4 --batch-size 2 --seed 100
```

切换 `--mode llm` 使用真实四角色规划与参数反馈，已完成上述闭环联调；`mock` 为确定性参数采样。`--compile-only` 仍连接 CARLA 发现道路，但不生成车辆、不产生结果或仿真反馈。`run.py` 是依赖本工程的入口，并非自包含的场景实现。

录制场景视频：

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py record --suite outputs\motor_vehicle_llm_final\suite.json --cases all
```

已生成视频清单见 [VIDEO_INDEX.md](docs/process_records/VIDEO_INDEX.md)。

## 初次交付时已运行与待验证

- 已运行：mock 四角色 + toy 一维运动学后端，3 轮、9 次执行（含两个对照）。产物在 `outputs/example_run/`。
- 已验证：场景约束、单变量干预、轨迹复现、负例不晋升为机制、运行目录不覆盖、四角色 API 请求路径、密钥不进入记录、坏 JSON 不回退 mock。
- 未运行：真实 LLM 服务，尚未配置 API key / base URL / model。接口测试使用模拟传输，不证明真实服务兼容性。
- 未运行：CARLA 后端端到端，检查时 `127.0.0.1:2000` 未连接成功。代码不构建、不启动 UE、不加载或保存地图。
- 未运行：Laya 推理。已找到 Python 包，但尚未找到或配置模型权重。

## 环境

2026-11-12 只读检查结果：

|项目|当前环境|
|---|---|
|建议解释器|`C:\SoftWare\MiniConda\envs\chat_carla\python.exe`（Python 3.10.21）|
|CARLA 模块|该环境已安装，导入路径 `...\site-packages\carla.cp310-win_amd64.pyd`|
|Laya|该环境已安装 0.4.29，包目录 `C:\SoftWare\MiniConda\envs\chat_carla\Lib\site-packages\laya`|
|OpenAI SDK|该环境已安装 2.28.0；本工程使用标准库 HTTP，因此不依赖 SDK|
|HF_HOME|`G:\AI\huggingface`；未在其 hub 一级目录发现 Laya/Vega 缓存，其他位置未全面搜索|
|默认 python|Python 3.14.9，未安装 carla/laya；能运行 mock+toy|

工程不修改现有 Python 环境，不安装依赖。mock+toy 仅需 Python 3.10+ 标准库。

## 快速运行

在本目录 PowerShell 执行：

```powershell
Set-Location 'C:\Users\LoongTory\Documents\ChatGPT\论文\scenario_evo_demo'
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode mock --backend toy --rounds 3
```

运行输出目录每次使用新时间戳。传入 `--out` 时目标目录不能已存在，避免覆盖实验。

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --doctor --check-carla
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -m unittest discover -s tests -v
```

doctor 只输出密钥是否配置，不打印密钥；`--check-carla` 只读连接当前服务器，不生成演员。

## 示例：前车急刹与延迟响应

两车同车道同速度行驶，前车在 1.5 秒时制动，主车延迟制动。初始间距 16 米，速度 15 m/s（54 km/h）。四个角色顺序运行，每轮共享结构化结果。

1. 风险假设智能体提出“急刹和延迟响应可能联合触发追尾”。
2. 场景构造智能体返回受约束 JSON。程序验证后执行，LLM 不能返回任意 Python 代码。
3. 失效分析智能体提出待验证解释，并请求两个预定义单因素干预。
4. 程序各执行一次“取消前车制动”“缩短主车反应时间至 0.2 秒”，保留其他输入。
5. 只有事实碰撞且两个完整对照均无碰撞，才记为 `supported_in_this_setup`。其他结果也进入记忆，标为不支持。
6. 调度智能体更新初始间距和反应延迟，探索该机制族的邻近范围。下一轮可以读取前面执行过的证据。

toy 示例中三个事实配置为 (16 m, 1.2 s)、(20 m, 1.3 s)、(24 m, 1.4 s)，均追尾；两个对照均安全。

**解释边界：** 该最小示例只演化一个预设机制族的参数；mock 的角色输出为脚本，不能作为 LLM 能力证据。对照说明当前模拟设置下的干预效果，不证明真实 ADS 的内部根因或普遍因果关系。主车是有意设置的延迟制动控制器，尚未接入真实 ADS。碰撞发生时刻与运动学 TTC 在产物中为不同字段。

## 配置真实 LLM（先用 toy）

工程已创建空密钥 `.env`，依据 `.env.example`。填写：

```dotenv
LLM_API_KEY=你的密钥
LLM_BASE_URL=你的服务API根地址（包含/v1，不包含/chat/completions）
LLM_MODEL=你的服务实际支持的模型ID
```

支持 Chat Completions 兼容接口。提供商和模型由你选择，本工程不预设某个当前模型。`LLM_JSON_MODE=true` 会请求 JSON mode；提供商不支持该参数时改为 false，仍要求输出 JSON 并执行本地校验。不承诺所有兼容服务都支持同样参数。真实服务需进一步联调。

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode llm --backend toy --rounds 1
```

一轮正常调用四次 LLM；3 轮正常调用十二次；不自动重试。运行会付费，额度取决于提供商。输入只包含示例场景、仿真摘要、机制记忆及工程提示词，不上传你的 PDF 或扫描本机项目。原始轨迹保存在本地。

密钥仅在本机 `.env` 填写即可，不必发到聊天。`.env` 已忽略；不要提交密钥。API 错误不会静默回退成 mock。故障时保留已有产物和 `error.json`。

## CARLA 接口

先在独立空测试世界手动启动 CARLA 服务；使用与服务器匹配的 Python API。不要在正在工作的校园地图或其他仿真会话中执行。

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --doctor --check-carla
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode mock --backend carla --rounds 1
# CARLA 适配器经实测修正后，再组合真实 LLM：
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode llm --backend carla --rounds 1
```

代码查找足够长的直线道路（独立空世界允许直行穿过路口），在当前地图生成两辆 Tesla Model 3 和一个碰撞传感器，临时开启同步模式；结束后销毁自己生成的演员并恢复世界设置。已有车辆、行人或同步 tick 会话时拒绝执行。它不会删除其他演员、切图或保存地图。进程被强制终止时 finally 无法保证运行，需手动检查测试世界。

CARLA 后端使用制动踏板控制而非 toy 的恒减速度，`lead_decel/ego_decel` 仅映射为踏板强度，不能解释为实测减速度；实际速度写入轨迹。两个后端应分别分析，不混合统计。每次对照重新生成两车，不依赖世界快照精确恢复；正式实验需加入多次重放及状态一致性检查。传感器无事件但出现几何重叠、或初始速度/间距不符合容差时，标记未完成，不晋升证据。CARLA 观察窗使用 `min(horizon, lead_brake_at + 2 + speed/min(ego_decel,lead_decel) + 1)`，其中 2 是 schema 最大响应延迟，因此同轮三个分支窗口相同；长时间无制动行驶可能离开直道，不能将其与目标交互混淆。

## Laya（可选，当前不需要安装）

你已经在 `chat_carla` 中安装了 **Laya 0.4.29**。包路径不等于权重路径。目前不需要重装，也不需要 Jev key。

若要尝试，提供一个本地 Laya 权重目录，至少包含：

```text
your_laya_checkpoint/
  rl_agent_config.json
  model.safetensors
  encoder/
  tokenizer/
```

在 `.env` 填 `LAYA_MODEL_PATH=权重目录绝对路径` 和 `LAYA_DEVICE=cpu` 或 `cuda`。本工程只加载本地权重，不自动下载。

```powershell
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode mock --backend toy --rounds 1 --scheduler laya
```

它只在“接受 LLM 扩展计划”和“重复当前配置”之间选择，不控制主车、不判断是否碰撞、不提供因果真值。英文问题与紧凑状态用于减少通用文本模型的输入负担；是否有效需要与规则调度和纯 LLM 调度比较。当前适配器依据本机 0.4.29 的 `Agent(..., backend='eager')` / `predict(state=..., questions=...)` 接口编写，尚未加载权重实测；返回结构等问题需实际联调。选择概率也未做自动驾驶领域校准。

## 文件与产物

```text
scenario_evo/agents.py          四角色与可选 Laya 适配器
scenario_evo/simulator.py       toy 一维模型
scenario_evo/carla_backend.py   CARLA 适配器
scenario_evo/pipeline.py        证据判定、记忆、产物
scenario_evo/llm.py             API 调用与用量记录
prompts/*.txt                  中文角色提示词
tests/test_core.py             核心行为与模拟 API 传输测试
outputs/<run>/manifest.json     后端、模式、解释器、模型ID
outputs/<run>/agent_messages.json 四角色输入输出（不含 API key）
outputs/<run>/llm_usage.json    调用用量与耗时（mock 为空）
outputs/<run>/memory.json       每轮条件、支持/不支持证据与引用
outputs/<run>/round_*/          场景、轨迹、两个对照、证据、下一步计划
outputs/<run>/summary.csv       每轮三次执行成本及结果
outputs/<run>/report.md         中文运行报告
```

## 下一步顺序

1. 配置 API，在 toy 上跑一轮真实四角色调用，检查输出与成本。
2. 准备独立 CARLA 测试世界，实测并修正双车适配器。
3. 换成独立的待测驾驶策略，加入重放、重复实验与相同预算对比。
4. 将预设干预扩展为受约束的可组合操作；引入独立失效分类，开展机制覆盖评估。
5. 再判断 Laya 调度是否降低成本，以及是否造成有效场景漏选。

目前代码未进行模型训练，不引入 LangGraph/CrewAI 依赖；多智能体通过明确的角色、JSON 合约与顺序状态传递协作。需要复杂分支、工具调用和并发时再扩展框架，CARLA 操作始终串行。
