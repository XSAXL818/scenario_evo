# 场景自进化：面向固定主车策略的「有价值失败场景」自动生成

给定一个主车算法与其行驶路线，自动搜索出**对合格策略可解、但当前主车失败**的测试场景，
并给出可核验的缺陷归因、参数空间失败边界与二维相图。

核心命题：**碰撞不等于有效测试**。一个场景只有当「存在可行通过方式而主车没通过」时，
才对被测算法构成有效证据；连完美驾驶员都过不去的场景是无效测试（垃圾进垃圾出）。

---

## 当前状态

| 指标 | 数值 |
|---|---|
| 判据版本 | `scenario-value-v2.0`（ROUND_02 修订） |
| 已仿真运行 | 593 次（剔除演示副本） |
| 去重后有价值场景 | **60** 个（`decision_limited` 60 / `actuation_limited` 0 / `self_induced_unavoidable` 0） |
| 覆盖场景族 | **5 / 10**（`cut_in`、`pedestrian_cross`、`brake_then_merge`、`cutin_online`、`queue_occupy`） |
| 机制槽位 | 5 / 30 |
| 互异缺陷签名 | 13（备选分箱 15） |
| 多样性 | Shannon 熵 2.282 nats，Chao1 丰富度 15.25 |
| 判据常数敏感性 | `decel` ±50% 内 valuable 恒为 60（不漂移） |
| 单元测试 | 255 项通过 |

> ROUND_02 修正了四处判据口径缺陷（邻道误判、接近速度口径、硬编码限速、报表污染），
> 详见 [STATUS.md](STATUS.md) §0。修正后 `self_induced_unavoidable` 归零——
> 原来 7 例均是把"邻道并排"当成"跟车过近"的伪归因。

> 完整快照与待办见 [STATUS.md](STATUS.md)。每轮与外部评审的往返记录见 [docs/rounds/](docs/rounds/)。

---

## 核心判据（v2.0）

场景被判为 **valuable（有价值）** 当且仅当三项同时成立：

```
valuable = ego_failed
         ∧ (reference_solvable ∨ self_induced_unavoidable)
         ∧ physically_consistent
```

1. **ego_failed —— 只用可观测事件，不用代理指标**
   仅接受 CARLA 碰撞传感器记录的主车碰撞，或红灯越线；
   `severity` / `RSS` / `TTC` / `jerk` 等代理量**不进入判定**，`stuck` 也不算失败
   （静止不动是合规让行，判为失败会凭空造出缺陷）。

2. **reference_solvable —— 合格策略可解**
   在危险起始帧，用**投影接近速度**（而非速度标量差）计算把接近速度消为零所需的减速度：

   ```
   usable_gap = gap - closing · actuation_lag        (actuation_lag = 0.2 s)
   a_req      = closing² / (2 · usable_gap)
   ```

   `a_req ≤ 8.0 m/s²` 即视为可解；横向转出冲突走廊（`lateral_escape`）是第二条可行途径。
   解析结论：`closing < 23.47 m/s` 时制动严格优于转向，故以制动为主判据。

3. **self_induced_unavoidable —— 主车自致不可避**
   若实际状态下所需减速度超过物理极限，则检查：一个遵守**路段挂牌限速**
   （由地图 OpenDRIVE 解析得到，`Town10HD_Opt` 为 `17.88 m/s`）且同车道跟车时距
   `≥ 1.0 s` 的合规主车在同一时刻能否避开。能避开 → 主车靠超速或跟车过近把自己送进死局。
   两个附加约束：反事实必须沿用与实际判定相同的**投影接近速度**；
   **跟车时距义务只在对手已位于自车车道内时成立**（邻道并排不负有该义务），
   车道归属未知时按不成立处理——宁可漏报，不可误归因。

4. **physically_consistent —— 物理一致**
   横向：仿真真值加速度取垂直于对手航向的分量，3 帧中值滤波后峰值 `≤ 3.0 m/s²`；
   纵向：对手制动减速度 `≤ 10.0 m/s²`（干沥青摩擦包络，拒绝"一帧瞬停"；
   对行人不适用，因为行人被撞后的加速度是接触冲击而非制动动作）。
   并剔除碰撞前 3 帧（接触冲击会污染采样）。不满足即为无效测试。

**引导量与判定严格隔离**：`search_guidance`（连续最小净距、危险分）只用于决定下一步采样在哪，
永远不参与 `verdict`，避免「引导把结论带出来」的自证循环。

---

## 支持的双层搜索

**一维自适应边界搜索**（`campaign.py search`）
粗扫定位碰撞区 → 用 `danger_score` 引导加密 → 对碰撞/安全相邻样本二分，
输出精确失败边界（实测分辨率可达 0.062 m）与等预算发现曲线。

**二维耦合相图搜索**（`--axis-y`）
先跑 `steps_x × steps_y` 粗网格，再对水平/垂直/对角相邻的碰撞分界点
按危险分优先级自适应插入中点。输出可解性-失败相图，直接呈现
「安全区 / 有价值缺陷区 / 物理不可解区」三类相区。

内置三种等预算策略：`guided` / `grid` / `random`，用于消融对比。

---

## 仓库结构

```
scenario_evo/            框架核心
  value.py               ★ 价值判据 v2.0（可解性、物理一致、缺陷归因）
  generator.py           搜索引擎（1D 引导/网格/随机 + 2D 自适应相图）
  suite_runtime.py       CARLA 执行器（策略注入、LOS 遮挡、多车事件调度）
  interaction.py         多车事件编译器与 EventScheduler
  suite_domain.py        场景族本体（10 族）与参数域校验
  report.py              缺陷卡片 + 三层带分母覆盖度 + 多样性统计
  visualize.py           CARLA 关键帧拼图 / 三联诊断图 / 二维相图
  campaign.py            CLI（search / report / visualize / replay / record）
tests/                   252 项单元测试
results/                 精简结果（搜索、报告、台账）
figures/                 论文级图（PNG，GitHub 内联可看）
docs/
  REVIEW_PROTOCOL.md     ★ 外部评审往返协议
  rounds/                每轮评审记录
  process_records/       历史过程记录、文献综述、实验台账
```

---

## 环境准备

需要 Windows + CARLA 1.0（`Carla/Maps/Town10HD_Opt`）。

```powershell
# 1) 启动无头 CARLA（独立空世界，端口 2100）
Start-Process 'C:\SoftWare\Carla-1.0\CarlaUnreal.exe' -ArgumentList `
  '-carla-rpc-port=2100','-quality-level=Low','-RenderOffScreen'

# 2) 预检：客户端指纹、地图、服务端版本
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' -X utf8 scripts\preflight.py --check-only
```

Python 依赖与 CARLA 客户端放在 `vendor/`（不随仓库分发），布局见
`scenario_evo/bootstrap.py`。

---

## 常用命令

```powershell
$py = 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe'
$env:CARLA_PORT = '2100'

# 一维边界搜索
& $py -X utf8 campaign.py search --family cutin_online --axis side_spawn_distance `
    --lo 10 --hi 22 --steps 7 --budget 12 --out outputs/search_x

# 二维耦合相图
& $py -X utf8 campaign.py search --family queue_occupy --axis side_spawn_distance `
    --lo 11 --hi 19 --steps 3 --axis-y side_merge_delay --lo-y 0.1 --hi-y 0.9 `
    --steps-y 3 --budget 14 --out outputs/search_2d_x

# 全工作区报告（不连接 CARLA）
& $py -X utf8 campaign.py report

# 出图：三联诊断图 / CARLA 关键帧拼图 / 二维相图
& $py -X utf8 campaign.py visualize --result <result.json> --case <scenario.json> `
    --phase-json <search_2d.json> --out figures

# 在 CARLA 中重放并录制视频
& $py -X utf8 campaign.py replay --case <scenario.json> --out outputs/rec_x --record

# 单元测试
& $py -X utf8 -m unittest discover -s tests -q
```

---

## 与外部评审的协作方式

本仓库按「评审方只读 GitHub、不直接改文件」的方式协作，循环规则、每轮应交付什么、
哪些产物评审方看得到（PNG 可以，MP4 不行），全部写在
**[docs/REVIEW_PROTOCOL.md](docs/REVIEW_PROTOCOL.md)**。

历史过程记录（早期周期在线决策、排队恢复、知识库等支线）见
[docs/process_records/](docs/process_records/)，入口为
[README_HISTORY.md](docs/process_records/README_HISTORY.md)。
