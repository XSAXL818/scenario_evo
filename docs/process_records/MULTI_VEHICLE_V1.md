# 双背景车交互首版实现与验证（2026-11-20）

> 后续更正：首版只监测自车碰撞，下文“无碰撞”不代表背景车未碰撞。背景车互撞监测与修复见 [NPC_COLLISION_AND_REACHABILITY.md](NPC_COLLISION_AND_REACHABILITY.md)。

本文件为首版阶段记录。后续已完成真实 LLM 闭环，并修复路口背景车路径跟踪，见 [MULTI_VEHICLE_LLM_LOOP.md](MULTI_VEHICLE_LLM_LOOP.md)；下文“未调用付费 LLM”仅指首版确定性采样联调。

研究主线：面向固定自车策略，通过经验检索和仿真反馈，持续生成、调整多车交互关系，探索不同类型的策略失误。

## 实现内容

正式产出统一为 `scenario.json` + `run.py`；运行后产生 `result.json`，可选录制 mp4。`run.py` 调用项目运行器，需保留本工程与相应 Python/CARLA 环境，不是独立场景代码。移除新导出和 doctor 中的 XOSC/XSD 依赖；历史文件保留。

新增 `carla-test-case-v2`：actors 保存背景车 id、角色、具体出生位姿、车型、巡航速度；events 保存动作和触发依赖。首版每车最多一个持续动作，支持制动和切入 ego_route；after 指前一动作已启动，不是已完成。校验引用顺序、数值、初始间距与完整场景内容指纹。结构不限定两辆背景车，但真实仿真目前仅验证两辆。

`brake_then_merge` 模板包含前车 lead 和侧车 merging。自车推进且接近前车时启动制动；随后侧车等待指定延迟、自车上一帧制动踏板门槛及前向距离窗口满足后切入。无强制超时回退。依赖在同一仿真步不级联触发。触发日志保留当时自车/背景车状态；started/completed/not_triggered 分别表示启动、完成和未触发。

运行器统一管理车辆、清理与每车轨迹/近失指标；自车策略仍为固定 BehaviorAgent normal，指纹 `036f83b5a3cb57bfe5a83ed92c245d61756a612fd55b402bc2ff76651d648f08`。多车目标有效性要求所有事件启动，且切入车进入路线或在动作启动后与自车发生匹配接触；无关碰撞不能替代未执行的切入。

发现旧 v1 cut_in 把 m/s 数值直接传给接收 km/h 的 VehiclePIDController。v2 正确乘以 3.6；v1 暂保留旧语义以支持历史案例重放。新旧速度语义不同，不能把结果直接当成同一运行语义比较。

四角色提示与 campaign 支持选择模板；LLM 当前调整受约束参数，不能自由编写事件图。本次真实仿真采用 mock 模式的确定性采样，未调用付费 LLM。四角色请求仅通过模拟传输测试，不能作为真实 LLM 多车效果证据。

## 真实 CARLA 证据

使用已安装 `C:\SoftWare\Carla-1.0`，独立离屏端口 2100，Town10HD_Opt；未构建 UE、未操作已打开的 UE 编辑器。沙箱内首次 RPC 连接失败，批准后沙箱外连接成功。

- `outputs/multi_vehicle_smoke_v1/`：初次连接失败，仅创建输出目录，无场景结果。
- `outputs/multi_vehicle_smoke_v2/`：seed 42 一个案例，前车制动、侧车距离窗口未满足，invalid，无碰撞。
- `outputs/multi_vehicle_smoke_v3/`：seed 100，4 个候选。前三个未触发，第四个完成两车交互，有效且无碰撞。该批结果用于接口联调，不是论文成功率实验。
- 第四例原运行：前车 6.50s 制动，7.45s 停下；侧车 7.55s 启动切入，9.75s 进入路线。
- `outputs/multi_vehicle_repeat_v1/`：第四例独立重放 3 次，均有效且无碰撞。切入启动为 7.55–7.60s，完成为 9.75–9.95s，最小 TTC 约 1.85–1.91s。支持交互过程可重复完成，不是逐帧确定性证明。
- `outputs/multi_vehicle_video_v1/case_000004/case_000004.mp4`：录制运行有效，两事件完成，无碰撞；已抽查三个时间点，能够看到侧车从右侧切入。

知识库已导入 smoke_v3 的 4 个候选，保留未触发经验与每车/事件证据，新增机制 `multi_npc_brake_then_merge_v1`，保持 candidate；重复运行与录像证据仍在各自输出目录。未将“场景有效”记作“发现失败”。

## 运行入口

```powershell
$env:CARLA_PORT='2100'
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py generate --mode mock --families brake_then_merge --count 4 --batch-size 2 --seed 100
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py replay --case outputs/multi_vehicle_smoke_v3/cases/case_000004/scenario.json
```

`--mode llm` 使用同一模板空间调用模型；`--compile-only` 仍连接 CARLA 发现道路，但不生成演员、不生成运行结果。默认 generate 仍为原三类单背景车，避免隐式改变历史任务。

## 验证与后续限制

33 项单元/接口测试通过，覆盖依赖、状态门槛、无超时绕过、初始重叠拒绝、指纹篡改检测、第三角色结构兼容、JSON/Python 导出、事件证据入库及四角色模拟请求。完整真实仿真与重复结果如上。

`outputs/single_vehicle_compatibility_v1/` 另对原三类单背景车各做一次真实 CARLA 回归，3/3 有效、无碰撞；这验证了本轮重构后的旧分支仍可执行，不是历史轨迹逐帧一致性证明。新批次未产生 XOSC 文件。

当前只验证直线路线的模板实例；道路合法变道、相邻车道持续可行性、曲线碰撞距离、背景车相互碰撞与责任尚未完整评价。事件触发时自车有制动，不证明制动由前车单独导致，也不自动证明碰撞可避免。拥堵/汇入的合理交通动机、更复杂事件链、跨策略运行适配器尚待实现。

下一步优先提高触发可达性：生成前结合自车速度范围和 NPC 速度检查窗口，结合未触发经验调整相对速度、距离和延迟；区分交互完成率、危险程度和新失误发现。不要通过绕过触发条件或单纯增加车辆追求表面危险。
