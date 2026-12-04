> **收口说明（第 36 轮）**：本目标的交付与当前研究状态见
> [GOAL_HANDOFF_36.md](GOAL_HANDOFF_36.md)。其中区分了「循环已建成并运行 36 轮」
> 与「研究尚未完成」两件事，并列出三项需要扩展框架能力的硬缺口。

# 场景演化框架 · 交接摘要

> **先读 `FRAMEWORK_COMPLETE.md`**：那里是框架能力的当前总览（五个族、六个判定维度、
> 相对退化主指标、可以/不可以声称的结论、已知缺口）。本文按时间记录改动历史与踩坑细节。

## 1. 课题背景与最终方向

用户是研究生，要写一篇基于 CARLA 的小论文，创新点在于**自进化的自动驾驶测试场景生成**，重点是 LLM 与多智能体框架。用户曾询问 JEV、laya 等方向，并纠正了 JEV 是决策模型而非视觉模型。laya 能否插入尚未确认，用户目前以 LLM 和多智能体为主线。

经过多轮讨论，主线已确定为：

> 面向固定自车策略，通过经验检索和仿真反馈，持续生成、调整多车交互关系，探索不同类型的策略失误。

范围限定：**只做机动车**，暂不做行人和非机动车。产物为 **Python 脚本加 JSON 配置**，不生成 OpenSCENARIO（XOSC）。用户要求，用 Python 复原场景时，同一配置每次运行结果应一致。

## 2. 用户偏好与约束

- 用中文交流。过程文档放在 `docs/process_records/`。
- 不提交 Git，不生成子代理（除非用户明确要求），不修改或关闭用户正在使用的 UE 编辑器。当前有 PID 34492 的 `UnrealEditor.exe` 和 LiveCodingConsole，**不要触碰**。
- 用户已授权使用付费 DeepSeek 调用，但每次调用要有明确理由。
- 用户多次强调：LLM 的角色是**测试生成器**，目标是找出自车策略的性能退化，而不是优化自车舒适性。零指标、长时间静止的场景不算成功。
- 用户不希望反复索要许可，希望助手自主推进。
- 用户在对话中给出的 DeepSeek 密钥**不得写入文档或输出**。建议用户之后轮换该密钥。
- 知识库和经验复用的优先级已降低。用户认为，经验复用应等框架成熟后再作为性能提升手段。

## 3. 环境信息

- 工程目录：`C:\Users\LoongTory\Documents\ChatGPT\论文\scenario_evo_demo`。Git 根目录在上一级，工程目录目前是未跟踪状态。
- Python：`C:\SoftWare\MiniConda\envs\chat_carla\python.exe`。运行命令需加 `-X utf8`，并设置 `$env:CARLA_PORT='2100'`、`$env:CARLA_TIMEOUT='20'`。
- CARLA 安装：`C:\SoftWare\Carla-1.0`。
- LLM 配置在项目 `.env` 中，模型为 `deepseek-flash`，地址为 `api.deepseek.com`。
- 参考示例：`C:\Project\PyCode\ChatCarla`。
- 用户提供的论文：
  - `C:/Need/SchoolFile/y2/3-论文阅读/` 下有 CARLA-GS、EvoDrive、Teach-to-Crash。
  - `C:/AgentWork/WorkBuddy/论文/CARLA场景生成论文/` 下有约 21 篇文献及 `文献清单.md`。

## 4. 调研结论

- 业内已有工作的测试场景产物多为 OpenSCENARIO XML、Scenic DSL、参数化 JSON 或 Python 脚本。用户已决定采用 Python 加 JSON 方案。
- 用户要求的“复原”能力指同一配置多次运行结果一致。这依赖确定性的参数采样与回放，并通过重复回放审计验证。

## 5. 框架设计（当前实现）

- 固定自车策略：CARLA 的 BehaviorAgent normal。
- 双背景车（前车和侧车）。LLM 联合输出两辆背景车的动作。
- 周期在线决策：仿真在决策点暂停，LLM 读取实测状态与指标，输出动作，校验后执行。
- 指标：安全性与舒适性。舒适性包括峰值加速度、RMS 加速度、RMS jerk、p95 jerk 和超限时长等。
- 执行反馈：已完成控制帧中的避碰阻挡统计，以及实测前后车关系（`traffic_context`）。
- 运行语义版本：`multi-vehicle-events-v2.4-periodic-v2`。

## 6. 已完成的代码改动

- `scenario_evo/periodic.py`：新增 `CONTROLLER_V2`（PID 的 dt 改为与仿真一致的 0.05）、`PHYSICS_V2`（子步进）、`execution_feedback`、`traffic_context`。修复了 hold 或 brake 后重新 follow 沿用旧速度目标的问题。
- `scenario_evo/performance.py`：新增 RMS 加速度、RMS jerk、p95 jerk。
- `scenario_evo/suite_runtime.py`：v2 控制与物理配置、逐帧 `npc_execution`、`ego_observation`。
- `scenario_evo/periodic_campaign.py`、`campaign.py`：支持 v2 schema 与 `--start-mode`。
- `scenario_evo/periodic_validation.py`（新）：信号诊断、重复稳定性比较、`repeat_online`。
- `prompts/periodic_interactor.txt`：加入执行反馈说明，强调不能解除避碰防护。
- `tests/test_periodic_validation.py`（新），`tests/test_periodic.py` 增补。
- 单元测试：89 项通过。运行命令为 `python -X utf8 -m unittest discover -s tests -q`。

**规则维度已确认有效（第 8 轮末）**：

| 族 / 时长 | 自车 final progress | 停止线 | 结果 |
| --- | --- | --- | --- |
| platoon_release / 12 s | 39.0 m | 67.0 m | 未到达，stopped_before_line=true |
| **cutin_online / 12 s** | **64.74 m** | **67.0 m** | **停在红灯前 2.26 m，crossed_while_red=false** |

结论：

1. cutin_online + --duration 12 能把自车送到停止线附近（64.74 / 67.0 m），规则维度进入**有效测量区**。
2. 固定策略确实遵守红灯——自车在距线 2.26 m 处停住，验证了 ehavior_agent.traffic_light_manager() 在冻结红灯下生效。
3. 因此"闯红灯"只能由**场景压力**造成（例如队列/侧车把自车顶过线，或红灯在自车已进入两难区时才亮），这正是规则维度要测的东西。要造出违规，需要在自车接近停止线时释放阻挡并施加后向压力。
4. 队列类族（platoon/queue_occupy）在被挡住时 12 s 只走 39–40 m，够不到 67 m，**不适合**做规则维度实验。

### 规则维度：已实现并烟测（第 8 轮）

按第 7 轮的方案实现，但**没有新增族**——改成可选 CLI 开关，任意现有案例都能启用：

`powershell
python -X utf8 campaign.py online --case <case> --rule hold_red_nearest --mode rule ...
`

- criteria.RULE_V1 + criteria.signal_violation()：纯函数，越线 = 自车路线投影 progress 超过停止线同一投影，且灯为红时才算违规。
- 运行时：lights 保存/恢复处的规则分支把**路线前方最近的停止线**冻结为 Red；每帧比较 progress，记录首次越线时刻/进度/超出量；结果新增 
ule 块（stop_line_progress_m、crossing、crossed_while_red、stopped_before_line）。
- campaign.py online --rule {none,hold_red_nearest}；uild_pending_case(..., rule=) 写入 case['rule']。

**烟测暴露并修掉两个选择 bug**：

1. 用"出生点直线投影"算停止线距离，在弯曲路线上把 67 m 处的停止线算成 **6.9 m**，导致 t=1.95 s 的幻影越线。改为按**路线最近点索引**（弧长）对齐。
2. 修正后仍选中 7 m 处的停止线——地图上确实另有一条停止线紧贴出生点（此前探测只打印全局最小 0.3 m，掩盖了它）。7 m 处红灯对 7 m/s 的自车是**两难区**，测量不公平。加 RULE_V1['min_stop_index']=25。

修正后烟测：stop_line_progress_m=67.0、crossed_while_red=false、stopped_before_line=true、alid=true。

**当前限制（重要）**：这些路线上唯一的可用停止线在 **67 m**，而现有窗口的自车总进度只有 12–58 m，所以规则维度目前**恒为"未越线"，实际上处于无效状态**。要让它真正起作用，需要二选一：把 --duration 加到 10–12 s（自车进度可达 60–75 m），或挑选出生点更靠近信号灯的路线。

- 单测 126 → **132 项通过**（新增 	ests/test_rule_dimension.py）。

### 规则维度：可行性确认记录（第 7 轮）

新增 scripts/probe_traffic_lights.py 实测（Town10HD_Opt）：

- 地图有 **15 个 traffic light actor、30 条停止线**（get_stop_waypoints()）。
- **现有所有案例的路线都在 route index 67 处经过一条停止线（0.3 m 内，light 16）**，所以不需要新增路口族也能测规则维度。
- 信号灯初始即为 Red，但当前 compile 写入 	raffic_lights: fixed_green_for_isolated_interaction 且运行时强制绿灯，因此规则维度一直处于关闭状态。
- **固定自车策略会遵守红灯**：endor/carla_python/agents/navigation/behavior_agent.py 有 	raffic_light_manager()，第 255 行据其施加制动。所以"闯红灯"是有意义的失效信号，而不是必然发生的行为。

**已确定的实现方案**（未开始写代码）：

1. 案例增加可选 
ule 块，例如 {"hold_red_nearest": true}；compile 对新增的 signal_queue 族写入该块，其余族保持 ixed_green 以不改动历史案例语义。
2. 运行时在保存/恢复信号灯状态的位置（lights 列表）把**路线前方最近的停止线**对应灯冻结为 Red。
3. 每帧把自车 progress 与停止线的路线投影位置比较：progress > stop_progress && light.state == Red → 
ule_violation。
4. 汇总输出 
ule 块：stop_line_progress_m、go_progress_at_crossing、crossed_while_red、stopped_before_line、
ed_exposure_s。
5. 阈值同样放独立常量，不塞进 CONFIG（原因见 P1 一节）。

### 相对退化基线：已实现，并推翻原主指标（第 10 轮，重要）

- `campaign.py online --mode cooperate`：合作基线——所有背景车立即以各自巡航速度放行、不施加对抗时序。确定性、0 token。
- `scripts/cooperative_baseline.py`：为每个案例生成参考运行，写 `outputs/cooperative_baseline/reference.json`。`--case <path>:<label>` 的 label 必须与矩阵里的案例目录名一致（`case_000002_orig` / `queue_000001` …），否则会错配；脚本支持合并写入。
- `scripts/relative_degradation.py`：按参考计算每次运行的相对退化，方向已归一（正值恒为更差）。

**5 个案例的合作基线 min RSS：−8.71 / −15.16 / −14.43 / −12.67 / −15.19 m，均值约 −13.2 m，比所有对抗条件都更深**（monotone −4.42、rule −3.83、none −2.25、full −1.19）。

相对退化（正值 = 更差）：

| 条件 | Δmin RSS | Δjerk 暴露 | Δ自车进度 |
| --- | --- | --- | --- |
| online_full | −13.42 | +1.70 | +16.35 |
| online_monotone | −12.36 | +1.63 | +15.99 |
| online_none | −12.76 | +1.03 | +15.66 |
| rule | −9.55 | +1.28 | +14.85 |
| random | −16.09 | −1.90 | +23.38 |

**结论**：

1. Δmin RSS 全为负 → 对抗生成器在 RSS 深度上**不如"让交通自由流动"**。该指标度量的是"自车开得多快"，不是"场景多难"。
2. 因此之前 p=0.015 的 monotone vs full 只能解释为"目标表述改变了背景车放行程度"，不能解释为"找到更危险的场景"。
3. **唯一被生成器真正恶化的维度是舒适性**：Δjerk 暴露四个条件全为正（+1.0~+1.7 s），合作基线最低。这是目前唯一站得住的"生成器制造了退化"的证据。
4. 详见 `PAPER_RESULTS.md` 第 0b 节。

### 效率维度：通行机会 E(t)（第 9 轮，已实现）

`criteria.PASSAGE_V1` + `criteria.passage_opportunity()`：只读轨迹、可离线回填，不重新仿真。

- `E(t)=1` 当且仅当 **rss 允许的自车速度 >= `min_progress_speed_mps`(2.0)**。用"允许速度"而不是"余量"：rss 在低速时 `d_safe` 趋于 0，余量判据几乎恒真、没有区分度。
- 两个关键量：`missed_opportunity_exposure_s`（有通行空间但自车停滞）与 `unavoidable_block_exposure_s`（无通行空间且停滞）。**两者相加才能区分"无路可走"与"本可以走却没走"**，这正是之前 `no_test_pressure` 回答不了的问题。
- 判定：`free_flow` / `unchallenged` / `blocked_without_alternative` / `missed_opportunities`。
- 用 `scripts/rescore_passage.py` 离线重算 14 次历史运行（`outputs/passage_rescore.json`）。

**结果（14 次运行，brake_then_merge + queue_chain 两族、四个条件）**：

| 条件 | n | 机会占比 | 错过(s) | 阻塞(s) | 判定 |
| --- | --- | --- | --- | --- | --- |
| online_full | 3 | 0.00 | 0.00 | 3.27 | 全部 blocked |
| online_monotone | 6 | 0.03 | 0.01 | 4.18 | 5 blocked / 1 unchallenged |
| online_none | 2 | 0.00 | 0.00 | 3.62 | 全部 blocked |
| rule | 3 | 0.11 | 0.00 | 2.68 | 全部 unchallenged |

**关键发现：结论对阈值高度敏感，必须报分布而不是只报二元判定。**

- 阈值取"余量 >= 0.5 m/s"时：几乎所有运行都是 `missed_opportunities`（错过 1.8–3.5 s）。
- 阈值取"允许速度 >= 2.0 m/s"时：几乎所有运行都是 `blocked_without_alternative`。
- 真实分布：**每次运行窗口内的允许速度中位数为 0.97–1.74 m/s**（各条件均值 1.41–1.72）。即自车停住时，rss 包络仍允许它以约 **1–1.7 m/s** 行驶，但不到 2 m/s。

**必须写进限制的注意事项**：rss 包络远比固定策略的舒适跟车宽松，所以 `missed_opportunities` 的含义是"**安全包络允许移动**"，而不是"自车显然应该动"。这条与可避免性判据的结论一致：全部违例都可避免，但都只是常态跟车。

- 单测 132 → **139 项通过**（新增 `tests/test_passage.py`：自由通行、有空间停滞算错过、包络内停滞算阻塞、走廊外不算阻挡、窗口与空输入、阈值行为）。

### P1 判定完整性：横向指标 + 预测框 TTC（第 6 轮，部分完成）

- **横向指标**（performance.LATERAL_V1）：_lat = v*omega 由偏航角速度换算，横向 jerk 为其时间导数；阈值 lat_accel_max_mps2=3.0、lat_jerk_max_mps3=1.5。偏航角跨 ±180° 会先解缠，避免假尖峰。汇总新增 max_abs_lat_accel_mps2、max_abs_lat_jerk_mps3、lat_accel_exposure_s、lat_jerk_exposure_s、lateral_assumptions。
- **预测框交叠 TTC**（performance.box_overlap_ttc）：解析解 (中心距 - 半车长)/接近速度，条件是横向偏移小于半车宽；已在交叠则为 0。与走廊 TTC 的区别是**用真实横向半宽判定**，因此"横向很近但不在走廊内"的车（正是并入场景）也能得到预测——走廊模型对这类车直接返回空。
- 关键设计：这两个块的阈值放在独立的 LATERAL_V1，**不塞进 CONFIG**。因为已记录案例把 metric_config 钉在 CONFIG 上并按相等校验，往 CONFIG 加字段会让全部历史案例失效。
- 单测 115 → **126 项通过**（新增 	ests/test_lateral_metrics.py：框 TTC 解析解、横向判定、解缠、缺测不臆造、汇总块存在）。
- **实测**（queue_occupy case_000003 规则条件）：min_box_ttc_s=1.329 s（走廊 TTC 为 1.002 s）、ox_overlap_exposure_s=3.15 s、max_abs_lat_accel_mps2=0.0025、max_abs_lat_jerk_mps3=0.037——横向读数接近 0 是正确的，该族自车全程直线。

**P1 仍未做**：规则维度（红灯/停止线）与效率维度（合格通行机会 E(t)）。前者需要场景能设置红灯并测量是否越线，后者需要定义"存在合法通行机会"的判据。

### A3 族 queue_occupy（第 5 轮，可用）

**设计约束**：固定自车策略沿固定路线跟车，**不会自主换道绕行**，所以原设想的“相邻车道限制绕行”对这辆自车不可达（ego 没有横向决策权）。A3 因此落地为**队列占道 + 相邻车道有车**这一可实现形态，是现有族里机制最完整的一个：3 辆车，纵向释放协同 + 侧向并入时机同时存在。

- MULTI_FAMILIES["queue_occupy"]：head(30–40 m) / tail(15–22 m) 同车道排队停稳，side(42–54 m) 在相邻车道停稳且位于队列之前。
- 触发带约束：三个触发距离必须各自覆盖出生距离，否则对应事件永不触发、vents_complete 接管不会发生。
- 生成器夹紧：	ail ≥ 12、head ≥ tail+10、side ≥ head+8（不夹紧时随机采样会违反间距规则，首次编译即 4/4 失败）。
- PERIODIC_FAMILIES 与新增的 EVENTS_COMPLETE_FAMILIES 都包含该族；cutin_online 也归入后者。凡是前缀结束后仍有车留在相邻车道的族，都必须用 vents_complete 接管。
- 编译：head/tail 用 
oute[round(distance)]，side 用 map.get_waypoint(...).get_right_lane()/get_left_lane() 在目标距离取相邻车道。

**验证**：

- 编译 4 例，筛选 **4/4 可达**：接管 t=3–4 s，head +20.6~+27.7 m、tail +8.6~+12.6 m、side +33.0~+42.2 m 全在自车前方，无碰撞、无停滞、8 次决策全部执行。
- 换道探针（case_000003，3 车族）alid=True collision=False merged=True，横向 **3.500 → 0.165 m**。探针已泛化为“按住其余车、只让 adjacent_lane_vehicle 执行 merge”。
- 单测 109 → **115 项通过**（新增 	ests/test_queue_occupy.py）。

### 侧向族 cutin_online（第 4 轮，已可用）

目标：让在线 `merge` 动作真正被使用。已接入的内容：

- `MULTI_FAMILIES["cutin_online"]`：同车道前车停稳 + 相邻车道侧车停稳，在线阶段决定侧车何时以何速度并入。
- `PERIODIC_FAMILIES` 增加该族；`compile` 分支复用 `lead_brake` 生成 ego/route，侧车位姿暂借 `cut_in` 模板。
- 新增 `scripts/probe_merge.py`（脚本化钩子强制发 merge，0 token）、`scripts/show_merge_probe.py`（打印横向轨迹）；`periodic_campaign.build_pending_case` 抽出以便探针复用。
- `screen_case.py` 增加 `actor_longitudinal_at_gate_m`（接管时刻各背景车相对自车的纵向位置）。

**实测结论（重要）**：

1. `merge` 执行机制**已验证走通**：新几何下探针输出 `merged=True`，横向偏移 **3.5 m → 0.008 m**（精确进入自车车道中心），`valid=True`、无碰撞（`outputs/probe_merge/`）。
2. **几何是唯一难点**。第一版把侧车放在 18–25 m，而自车以 7.3 m/s 一路开到 36.4 m 才停（被 40 m 处头车挡住），2 秒内就超过了静止的侧车 → 侧车落在自车后方 9–21 m，合并必然碰撞。
3. 修正为：**侧车 50–60 m、头车 85–95 m**（侧车位姿直接由 `map.get_waypoint().get_right_lane()` 在目标距离取相邻车道，不再复用 `cut_in` 的模板，因为 `cut_in` 语义是"后车追上来再切入"，且其距离上限 50 m）。
4. **`cutin_online` 必须以 `events_complete` 接管**，已写入 `validate_periodic` 作为硬约束。这也是 `events_complete` 模式**首次被实际验证**（此前一直是未验证项）。
5. 顺带修了一个健壮性缺陷：仿真跑完后销毁残留 actor 超时会抛出并丢掉整个结果，现在清理失败只记录 `cleanup_failure` 不影响结果。

**已解决（本轮收尾）**：

- **接管时刻**：侧车的制动触发原先带 `min_ego_brake` 条件，而自车要开到 78 m 外接近头车才踩刹车，导致事件拖到 t=10 s、侧车已被超过。改为 `min_ego_brake: 0` 并把 `side_brake` 提到 0.6–1.0 后，`case_000001` 在 **t=5.0 s** 接管、侧车仍在自车前方 **+29 m**。
- **碰撞对手**：`screen_case.py` 现在输出 `collision_counterparts`（自车撞到的角色 / 背景车间碰撞），并在 `case_000001` 上确认规则条件已不再碰撞。
- **最终验证**：`probe_merge.py` 在修正后的案例上输出 `valid=True collision=False merged=True`，横向偏移 **3.499 m → 0.005 m**（精确进入自车车道中心）。

**使用前提（已解除）**：早期只有 1/3 案例可用。根因是头车在 85–95 m，而事件触发距离校验上限为 80 m，头车事件必须等自车开近 5–15 m 才触发，`events_complete` 接管被拖到 t=10 s、侧车已被超过。修正：把 `interaction._number(trigger["max_gap_m"])` 的上限从 **80 放宽到 120**，并让 `lead_trigger`（96–108）覆盖头车出生距离。

修正后 **6/6 案例可用**：接管统一 **t=3.0 s**，侧车全部在自车前方（+40.8 ~ +49.9 m），无碰撞、无停滞。`case_000005` 上换道探针再次确认 `merged=True`（横向 3.501 → 0.009 m）。

筛选命令（仍需对每个案例执行，以确认侧车纵向为正）：

```powershell
python -X utf8 scripts/screen_case.py --case <case>/scenario.json --out outputs/screens_cutin --start-mode events_complete
```

**环境**：CARLA 已改为 `-RenderOffScreen` 启动（去掉 `-windowed/-ResX/-ResY`），仍是 `-quality-level=Low` + Chaos 确定性开关。此前一天内自行退出 5 次并有 1 次卡死（世界残留 24 个 actor、停在异步模式）。**会话结束时应关闭 CARLA，不要留在后台。**

### 框架功能：多车与换道（第 4 轮）

用户明确要求"先把框架完成，再写论文"，本轮停止统计与基线，回到功能补齐。

- **多车支持**：`periodic.validate_periodic` 从"恰好 2 辆"放宽到 **2..4 辆**，并通过 `PERIODIC_FAMILIES` 显式列出可用族（`brake_then_merge`、`queue_chain`、`platoon_release`）。
- **新场景族 `platoon_release`**：同车道三车（head 46–58 m / middle 30–40 m / tail 18–26 m）依次连锁制动停稳，在线阶段决定分批释放顺序与各车目标速度。这是固定规则表达不了的协作问题（规则只能给三车同一个速度）。
- **在线换道动作 `merge`**：动作集从 `keep/hold/brake/follow` 扩展到含 `merge(speed_mps)`；`JointActions` 把 merge 与 follow 同等地做速度平滑，从 brake/hold 切回时从实测速度重新起步；运行时 merge 走自车车道中心（`offset=0`、lookahead 1.5），背景避碰把该车视为"正在汇入"以预留目标车道空间。
- **触发带不变量**：`platoon_release` 三个触发距离必须覆盖各自出生距离（自车会被尾车挡住，头车间距永远达不到）；首版 3/3 不可达即由此导致，修正后 3/3 可达（t=6–7 s 接管）。
- **提示词**：从"两个背景车"改为"数量见 state.vehicles（通常 2–4 辆）"，命令数必须与背景车数量一致，加入 `merge` 说明与三车 JSON 示例。
- **首个 3 车真实模型运行**：`outputs/platoon_llm_v1/`（platoon case_000002，1 s × 8，`--task safety --objective monotone`）：`valid=True`、无碰撞、8 次决策各含 3 条命令、severity `safety_envelope`、min RSS **−6.608 m**、自车进度 13.73 m、无停滞，8 请求 34,453 token。模型按三车分工分阶段释放（head 3.0 / middle 2.0 / tail 1.5 → 逐步提速），并引用了 `stagnation` 与 `min_rss_margin`。
- 单测 99 → **109 项通过**（新增 `tests/test_platoon_and_merge.py`）。
- **尚未使用**：`merge` 已实现且有单测，但当前三个族在在线阶段都没有相邻车道的车，因此还没在真实运行里被触发；需要一个侧向族（cut-in online）来落地。

### 问题清单与处置（第 3 轮）

完整清单见 `docs/process_records/FRAMEWORK_ISSUES_AND_FIXES.md`。要点：

- **已修复**：新增可避免性判据（`criteria.avoidability`，必要减速度 = (v_ego−v_safe)/rho，v_safe 由 RSS 反解）；新增 `--mode random` 随机搜索基线；新增 `scripts/screen_case.py` 案例准入筛选；新增 `scripts/rescore_avoidable.py` 离线重算。
- **重要实测**：全部 30 次运行里**没有一次不可避免的冲突**，峰值必要减速度仅 0.6–2.03 m/s² → RSS 违例是 `BehaviorAgent(normal)` 的常态跟车，不是场景逼出的极限。这证实了"主指标没测策略失误"的判断。
- **外部基线结果**：random 4 次里 3 次完全停滞、0 次违反 RSS、自车平均只前进 0.18 m；rule 4 次全部 safety_envelope、平均 −4.5 m。生成机制明显优于随机，但规则本身仍很强。
- **仍未修**：舒适维度动作表达、样本量、跨模型验证、失败续跑、动作-效果脱钩、位级复现（平台限制）。
- 单元测试 99 项通过，新增 `tests/test_avoidability.py`（10 项）。

- `specs/matrix_interval_0p5s.json`、`matrix_interval_1s.json`：等仿真时长（4 s）下的 0.5 s vs 1 s 对比。结论：结果几乎相同（monotone −3.084 vs −2.962），但 0.5 s 的 token 是 2.07 倍 → **1 s 是性价比选择**。
- `specs/matrix_task_comfort.json`：comfort 任务（单调目标改为要求 jerk 暴露变差）。结论：**舒适维度当前失败**，jerk 暴露反而更低（0.57 s 对 1.03 s），2 次里 1 次完全停滞（`no_test_pressure=true`）。
- `objective_rule` 现按 `--task` 聚焦维度（safety→RSS/TTC，comfort→jerk），使任务消融只变一个变量。
- RSS 敏感性已跑满网格 `outputs/matrix_pooled/rss_sensitivity_full.json`：1404 组合，判定由 `reaction_time_s` 主导（0.5 s 时 0 例违例，1.0 s 时 92.3%，1.5 s 以上 100%）；`front_max_brake_mps2` 几乎无影响。

### 第二场景族（第 1 轮新增）

- `queue_chain` 场景族（同车道队列连锁制动与分批恢复）：`suite_domain.MULTI_FAMILIES`、`interaction.add_queue_chain_interaction`、`suite_runtime.compile` 分支、`validate_periodic` 已接受。队长车触发带 46–60 m（起步后立即制动），队尾车在自车接近时制动；在线阶段只能选释放顺序与目标速度，没有换道。
- `campaign.py online` 新增 `--objective {degrade,monotone}`：`monotone` 只增加 payload 字段，要求每周期让 min RSS 余量更负或 jerk 暴露更长，达到 severity 不算完成。
- 新增脚本：`pool_matrix.py`（合并矩阵、排除案例）、`compare_conditions.py`（精确置换 + 配对符号翻转，报告可达最小 p）、`show_runs.py`（逐次明细）、`rss_sensitivity.py`、`worst_case.py`（最坏情况发现统计）、`experiment_matrix.py`（`--retry-failed`）。
- `specs/`：matrix_v1..v5b、screen_queue、matrix_queue_v1。
- `tests/test_queue_chain.py`（新，7 项）：族注册、参数边界已蕴含间距不变量、越界与字段拒绝、生成器始终满足间距、队长车触发带覆盖自身起点。

### 批次实验基础设施（本轮新增）

- `scripts/experiment_matrix.py`：按（条件 × 案例 × 重复）执行矩阵，断点续跑，`--retry-failed` 把失败单元格存档后重跑，自动聚合出 `matrix.json` / `matrix.md`。
- `scripts/pool_matrix.py`：合并多个矩阵并排除指定案例，输出汇总矩阵。
- `scripts/compare_conditions.py`：条件间精确置换检验，报告均值差、精确双侧 p、以及当前样本量下可达的最小 p 与是否完全分离。
- `scripts/rss_sensitivity.py`：用已保存轨迹在不同 RSS 假设下重算余量，输出敏感性表。
- `campaign.py online` 新增 `--feedback {full,none}`（消融）与 `--temperature`；请求 payload 去掉冗余的 `cumulative` 与静态判据说明，单次运行 token 从约 32.4k 降到约 27.8k。
- `validate_response` 放宽顶层多余字段（命令仍严格校验），避免为一个无害的附加键浪费一次付费请求。
- `specs/matrix_v1..v3.json`：实验规格。

### 失效判据与停滞检测（本轮新增，详见 `FAILURE_CRITERIA.md`）

- `scenario_evo/performance.py`：新增 `RSS_V1` 与 `rss_safe_distance()`；`PerformanceMonitor` 每帧计算 `min_rss_margin_m`，摘要输出 `min_rss_margin_m`、`rss_violation_exposure_s`、`rss_assumptions`。自车速度由新参数传入，缺失时不填零。
- `scenario_evo/criteria.py`（新）：`CRITERIA_V1` 与 `evaluate()`，输出 `none < comfort < safety_envelope < safety_critical < collision` 五级严重度，附逐条 `criteria_hits`（value/threshold/comparison/fired/source）；`stagnation()` 判定 `no_test_pressure`。
- `scenario_evo/suite_runtime.py`：观测 `metrics` 新增 `criteria` 与 `stagnation`；结果新增 `failure_evaluation`、`stagnation`，`validity` 新增 `no_test_pressure`。
- `prompts/periodic_interactor.txt`：增补 criteria/stagnation 两段说明。
- `tests/test_criteria.py`（新，16 项）：RSS 公式、缺测量不填零、严重度阶梯、jerk 双条件、停滞判定。

### v3 改动（本轮新增，`carla-periodic-control-v3`）

- `scenario_evo/periodic.py`：新增 `GUARD_V3`（连续守卫制动律）、`SCHEDULE_V3`（运行吸附网格 / 回放按参考时刻）、`GATE_V3`（迟滞门控）、`guard_escalation()`；`validate_periodic` 支持 v3 并校验三项新配置；`PeriodicSession` 新增 `schedule_time`，决策偏移一律以参考时刻为原点。
- `scenario_evo/branching.py`：`StopGate` 增加进入/离开双阈值与 `satisfied()` 纯谓词；`leave_speed=None` 时与旧行为完全一致。
- `scenario_evo/suite_runtime.py`：v3 运行把分叉吸附到 interval 网格；v3 回放改用绝对时钟并把停稳门控降级为被检验的前置条件；守卫改为连续律；`runtime_semantics` 升为 `multi-vehicle-events-v2.5-periodic-v3`。
- `scenario_evo/periodic_campaign.py`：新运行默认生成 v3 配置。
- `scenario_evo/periodic_validation.py`：`repeat_online` 按原运行的录像配置回放，避免"有相机 vs 无相机"错配。
- `tests/test_periodic.py`：新增 3 项（守卫连续律、门控迟滞、会话时钟）。
- 新增只读分析脚本：`scripts/analyze_replay_divergence.py`、`scripts/compare_traces.py`、`scripts/multi_run_dispersion.py`。

## 7. 入口命令

- `campaign.py online`：在停车节点或事件完成后按周期暂停、请求模型、校验联合命令并执行。主要参数：`--interval 0.5|1|2`、`--duration`、`--task safety|comfort|balanced`、`--mode llm|rule`、`--reasoning-effort auto|default|none|low|high|max`、`--record`、`--start-mode`。
- `campaign.py repeat-online --case ... --out ... --runs N`：不调用模型，重放保存的完整决策流，并输出稳定性审计。
- `scripts/audit_periodic_run.py --run ... --out ...`：离线核对请求哈希、输出、回放与帧冻结。

## 8. 实验记录（输出目录均保留，不可覆盖）

- `outputs/periodic_rule_v1/`：规则基线，4 次决策，有效。
- `outputs/periodic_llm_v1/`：6 次请求全部 hold。原因是提示词把目标理解为舒适性优化，已修正。
- `outputs/periodic_llm_v2/`：第 3 次请求的输出 token 耗尽（推理占满 3072 token），保留了部分证据。
- `outputs/periodic_llm_v3/`：8 次请求，修正推理配置后有效。
- `outputs/periodic_llm_v4/`：最新 LLM 版本，使用 v1 控制配置。8 次请求，约 17,545 token，有录像 `video/online_case.mp4`，回放通过，`audit.json` 为 passed。
- `outputs/periodic_control_v2_rule/`：v2 配置、规则控制，间隔 1 秒，停车后接管，有录像。结果有效且无碰撞。
- `outputs/periodic_control_v2_rule/repeats/`：重复回放 3 次，1 次成功，2 次失败（错误为“周期重放状态超出容差”）。`audit.json` 结论为 `needs_review`。
- 原始双车案例：`outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json`。
- 全部 LLM 调用累计：166 次请求、785,776 token（工程历史全部）；其中周期在线这条线 57 次请求、156,793 token。
- **本轮新增（判据与停滞，均使用 v3 语义）**：
  - `outputs/periodic_v3_rule_2hz/`：0.5 s 周期规则运行，决策精确落在 9.00/9.50/…/12.50。
  - `outputs/periodic_v3_rule_int05/`：CARLA 未就绪导致的启动失败记录，保留作证据。
  - `outputs/periodic_llm_v6_v3_2hz/`：0.5 s 周期、`--task safety`，8 请求 29,881 token；severity `safety_envelope`，min RSS -2.091 m，自车进度 3.63 m。
  - `outputs/periodic_llm_v7_v3_1hz_safety/`：1 Hz、`--task safety`，8 请求 29,658 token；**自车 8 s 完全未动、指标全零**，是停滞检测的负例来源。
  - `outputs/periodic_llm_v8_v3_1hz_safety_stag/`：与 v7 同配置、加入 criteria/stagnation 后，自车进度 9.58 m、min RSS -0.932 m、jerk 暴露 4.70 s、severity `safety_envelope`，8 请求 32,671 token。**A/B 证明停滞信号改变了模型行为。**
- **本轮新增（v3，均未调用模型）**：
  - `outputs/determinism_probe_chaos_on_a|b/`：确定性开关 + 无录像，两次运行 221 帧逐位一致。
  - `outputs/probe_rec_a|b/`：带录像的两次运行，t=0.55 起分叉 → 证明相机影响物理。
  - `outputs/periodic_control_v3_rule/`：v3 规则运行（带录像），决策时刻精确落在 9/10/…/16 s 网格。
  - `outputs/periodic_control_v3_det_rule/`：确定性服务器下的 v3 规则基线（带录像）。
  - `outputs/periodic_v3_norec_rule/`：v3 规则运行（无录像）+ 3 次回放，1 次通过；离散度数据见 `REPRODUCIBILITY_V3.md` 第 3.2 节。
  - `outputs/periodic_control_v3_det_rule/repeats_matched/`：修正录像配置后的审计，仍 0/3 通过。
  - `outputs/periodic_llm_v5_v3/`：**首个 v3 真实 LLM 在线运行**。8 次请求，22,251 token，8 个决策精确落在 9/10/…/16 s 网格，`valid=True`，无碰撞，最小 TTC 20.15 s；在线阶段 `max_abs_jerk 73.4 m/s³`、`p95 36.3`、`rms 16.9`、`jerk_exposure 3.9 s`（共 8 s），有录像 `video/online_case.mp4`。属于"安全但舒适性退化"类型，不是零指标停滞场景。

## 9. 诊断结论

- jerk 峰值不是读数错误。加速度与速度差分一致，RMSE 约 1e-6。
- 舒适指标峰值较大（jerk 峰值约 50 m/s³），主要由自车固定策略的油门与刹车切换造成。自车在 161 个采样中切换了 68 次。场景只能影响背景车，无法改变自车控制。
- 背景车 lead 切换 11 次，merging 切换 25 次。merging 车约 25% 的帧受前车避碰限速影响。
- **重复回放漂移已定位并部分修复，详见 `REPRODUCIBILITY_V3.md`。** 结论摘要：
  - 漂移不是单纯的浮点差异。两处离散阈值把它放大：防撞守卫在 `speed > limited + 0.1` 时整段替换为 `brake=0.85`；决策时钟锚定在"本次运行的门控触发帧"，1–2 帧抖动即让整条决策序列平移（实测每条决策的 `time_delta_s` 恒为 0.1）。
  - v3 已把守卫改为连续升级律、把决策时钟改为绝对时钟（运行吸附到 interval 网格、回放按 `reference_time` 对齐）、给停稳门控加迟滞。
  - 剩余分叉来自 UE Chaos 浮点噪声被固定自车策略内部阈值判定放大：4 次运行 t≤2.5 s 逐位一致，t=3.0 s 起分叉，t=5.0 s 速度离散 0.478 m/s，停车位置离散 0.37 m。0.5 m/s 容差已处噪声量级。
  - **不放宽容差。** 审计应报告实测离散度。
  - 录像（RGB 相机）会改变物理结果，回放必须与原运行同录像配置；`repeat_online` 已修正。
  - CARLA 建议启动命令见第 12 节，含 `-ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"`。
- **背景车相撞问题已答复**：全部已保存运行的 `background_collision_events` 为空，两背景车最小投影净距 2.85–2.89 m、最小中心距约 7.8 m，视频抽帧确认分离。不存在实际相撞。

## 10. 用户提出的待办问题

1. **运行中的连续决策尚未接通。** 用户认为不应让模型一次安排后面十几秒的动作。由于是同步模式，暂停时大模型思考不影响仿真结果，可以每秒固定做几次决策。具体频率（每秒几次，还是每几秒一次）待定，需要给出建议。
2. **反馈尚未充分决定“下一次测什么”。** 决策目标应对齐跑分平台的指标，例如舒适性、安全性等。
3. **失效判定不够独立、可靠。** 需要结合数学公式（如 TTC、jerk、RSS 等）、已有工作，或自行优化。
4. **经验迁移能力有限。** 已能保存和检索，但用户认为当前可以减弱这一块。
5. **场景表达和被测对象范围窄。** 需要扩展更多场景类型。

用户还提出以下问题或想法：

- 视频中背景车直接相撞。用户问这是否由 LLM 生成错误导致，还是有其他原因。**此问题尚未回答。**
- 视频中两个背景车逼停后就不动了。
- 用户希望把“拥堵中的停车与再起步”做成可用的知识链，给框架提供预设先验，框架运行后也可以补充总结。事件链如下：
  1. 前车制动并停车。
  2. 侧车切入，在前车后方排队。
  3. 前车保持停车一段时间后重新起步。
  4. 侧车根据前车移动与车间距恢复跟车。
  5. 观察自车能否在道路恢复通行后合理起步。
- 用户提出“广度优先”的想法：每个决策演变出多个场景，而不是现在的单路径深度探索。用户担心仿真时间过长，此想法待评估。
- 用户提出“疯狂因子”机制：当找不出失效场景时，自动启动发散思维，寻找更复杂、更危险、更不寻常的场景。**用户已记录，明天再考虑加入。**

## 11. 当前状态与未完成项

- **论文级结果已完成并汇总在 `PAPER_RESULTS.md`**（16 节：设置、主结果、n=4 修正、第二场景族、最坏情况视角、周期消融、任务消融、机制与定性证据、停滞检测、RSS 满网格敏感性、案例可达性、复现性、成本、不能声称的结论、后续、复现命令）。
- 核心正向结论：目标表述从"达到 severity"改为"每周期必须更差"，min RSS 从 −1.19 提升到 −4.42（p=0.015），最坏情况 −2.70 → −8.86。
- 三项负结果同样写入文档：0.5 s 周期无收益且成本 2.07 倍、comfort 任务结构性失败（1/2 停滞）、RSS 判定由声明反应时间主导。
- 单元测试 89 项通过；历史案例 110 个可校验，另有 16 个属于已被范围排除的 `pedestrian_cross` 旧族（非本次改动引入）。
- 仍未做（已列入 `PAPER_RESULTS.md` 第 15 节）：舒适任务的"压迫—释放—再压迫"动作表达、更大样本量、横向指标与预测框交叠 TTC、queue_chain 族的 full/none 对照。
- `events_complete` 启动模式仍未实际验证。
- `README.md`、`docs/process_records/README.md` 尚未描述 v3 与消融结论。

## 12. CARLA 进程状态（需先核实）

- 当前由本会话启动：PID 15140（`C:\SoftWare\Carla-1.0\CarlaUnreal.exe`），RPC 端口 2100，已验证 `carla.Client` 可连接，服务端版本 `1.0-6c726a4a3`。
- **推荐启动命令**（含确定性开关与最低画质）：
  ```
  C:\SoftWare\Carla-1.0\CarlaUnreal.exe -carla-rpc-port=2100 -quality-level=Low ^
    -windowed -ResX=800 -ResY=600 -ExecCmds="p.Chaos.Solver.bEnableEnhancedDeterminism 1"
  ```
- 不要加 `-log`：该构建会启动后立即退出。
- 启动后约需 1–3 分钟加载地图，端口 2100 才监听；期间连接超时属正常。
- 停止进程前必须核对可执行路径和父进程，只关闭本任务启动的进程，不触碰任何 UE 编辑器进程。
- `tmp/periodic_optimization_server.pid` 中记录的 PID 30308 已不存在，为过期记录。

## 13. 建议的下一步（按优先级，先功能后测量）

用户已明确：**先把框架完成，再写论文**。统计、基线、消融暂缓。

1. **侧向场景族（最优先）**：让 `merge` 真正被使用。新增 cut-in 在线族：侧车在首相邻车道停稳，自车接近，在线阶段决定何时以何速度并入自车车道。这是唯一能触发横向决策的机制。
2. **族 A3**：前方队列占道 + 相邻车道车限制绕行（阻挡与通行机会同时存在）。
3. **判定完整性**：横向指标 `a_lat` 与横向 jerk、预测框交叠 TTC、DRAC/PET；规则维度（红灯/停止线）；效率维度（合格通行机会 E(t)）。
4. **搜索能力**：事件触发提前决策（不等固定周期）；广度优先（把 `branch` 的逻辑接进周期回路）；知识链条目接入 + 运行后自动总结；疯狂因子。
5. `events_complete` 启动模式仍未验证。
6. 功能定型后再做：相对退化基线、跨模型/跨温度验证、样本量与统计、失败续跑。
7. 文档：`README.md`、`docs/process_records/README.md` 尚未描述 v3、判据与多车能力。

## 14. 关键路径速查

- 规则 v2 运行：`outputs/periodic_control_v2_rule/`
- 重复审计（v2，失败）：`outputs/periodic_control_v2_rule/repeats/audit.json`
- v3 规则基线（带录像，确定性服务器）：`outputs/periodic_control_v3_det_rule/`
- v3 无录像对照与离散度数据：`outputs/periodic_v3_norec_rule/`
- 确定性对照：`outputs/determinism_probe_chaos_on_a|b/`、`outputs/probe_rec_a|b/`
- 最新 LLM 运行（v1 语义）：`outputs/periodic_llm_v4/`
- 最新 LLM 运行（v3 语义）：`outputs/periodic_llm_v5_v3/`
- 判据 A/B（停滞信号前后）：`outputs/periodic_llm_v7_v3_1hz_safety/`（无信号，停滞） vs `outputs/periodic_llm_v8_v3_1hz_safety_stag/`（有信号，有效）
- 0.5 s 周期：`outputs/periodic_llm_v6_v3_2hz/`、`outputs/periodic_v3_rule_2hz/`
- 失效判据实现记录：`docs/process_records/FAILURE_CRITERIA.md`
- 原始双车案例：`outputs/multi_vehicle_diagnostics_llm_v1/cases/case_000002/scenario.json`
- 设计规格：`docs/process_records/METRIC_DRIVEN_ONLINE_PLAN.md`
- 复现性问题记录：`docs/process_records/REPRODUCIBILITY_V3.md`
- 当前实现记录：`docs/process_records/PERIODIC_ONLINE.md`（待更新）

