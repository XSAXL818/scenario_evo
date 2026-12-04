# 收口报告：专家面板 + 追加式台账的迭代循环（第 36 轮）

> 目标原文：**"可以设置几个专家讨论，然后排出去干活通过实验记录来继续迭代优化"**
> 本文档是这一目标的交付说明。它同时说明**目标已达成**与**研究本身尚未完成**——两者不同。

## 1. 目标达成情况

| 目标要素 | 交付物 | 证据 |
| --- | --- | --- |
| 设置几个专家讨论 | `EXPERT_PANEL.md`：4 个常驻角色（E1 指标与统计、E2 场景与机制、E3 复现性与工程、E4 论文与主张），固定职责、统一 JSON 输出格式、一条决策规则「冲突时不投票，改为设计能区分两者的实验」 | 文件存在；角色被实际派出 7 次 |
| 派出去干活 | 7 次实际派出：E1/E2/E3/E4（第 1 轮）、R1 统计审稿 / R2 定位审稿（第 28 轮）、e5 文献普查（第 24 轮） | 每位的产出都被采纳或否证并写入台账 |
| 通过实验记录迭代 | 追加式台账 125 条：45 refutes / 67 supports / 9 inconclusive；人读 `EXPERIMENT_LEDGER.md`、机器读 `experiment_ledger.jsonl`、全量渲染 `EXPERIMENT_LEDGER_FULL.md` | `scripts/ledger.py --list` 可复算 |
| 持续优化 | 36 轮迭代，每轮的主张都因某条台账条目而缩小或撤回；过程本身被写成论文 §8 | 骨架 §8 列出 6 个代表性片段 |

**该循环已建成并运行了 36 轮**，且它的产出是可审计的：任何一条主张都能指到台账编号与产物路径。

## 2. 验证扫描（第 36 轮实测）

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 单测 | `python -m unittest discover -s tests -q` | **169 项通过** |
| 环境前置 | `scripts/preflight.py --check-only` | **OK**（Python 3.10.21，pyd sha256 `5a4c99bc…`，需服务端时另跑完整模式） |
| 规格 vs 磁盘 | `scripts/audit_spec_disk.py` | 58 应有 / 51 完成 / 7 失败 / 2 未声明条件 / 4 超额 run（均已记录在案） |
| 身份一致性 | `scripts/verify_identity.py` | 检查 103 个运行，**0 不一致**，15 个无对应基线 |
| 文档一致性 | `scripts/check_consistency.py` | 台账引用 26 条零缺失、章节编号无重复、关键数字与产物一致 |

## 3. 研究本身的真实状态（尚未完成）

**这一节很重要：目标达成不等于研究成功。**

### 3.1 手上有什么

| 类别 | 内容 |
| --- | --- |
| 正面贡献 1 | **九个难度代理量的 ∂/∂v 推导表**（§2.0）：除碰撞率外每一个都显式含自车速度，因此「对抗 vs 合作」的差异首先度量的是两种条件对自车速度的影响 |
| 正面贡献 2 | **横向舒适度的构造性缺陷**（§2.0.1）：`a_lat = v·ω`；3,629 个静止帧中 3,504 帧（96.6%）精确为 0，其余 125 帧最大 2.6×10⁻⁵ m/s²（阈值的 9×10⁻⁶ 倍）；运动帧均值也比阈值低三个数量级 |
| 正面贡献 3 | **方法学**（§8）：45 条推翻的可审计记录；六种证据形式（统计、图像、文献、代数、审稿）各推翻过一次；抽出四条可复用检查 |
| 负面结果 | 九条（N1–N9），各带台账编号与可复算产物 |
| 零结果 | 唯一有匹配参照的比较：去掉速度项后 rule vs random 不分离（配对 3/5，p=0.4375） |
| 工程交付 | 169 项测试、~16 个脚本、2 张图、5 份过程文档 |

### 3.2 被撤回的主张（全部留痕）

| 主张 | 台账 | 撤回依据 |
| --- | --- | --- |
| min RSS 余量可作难度指标 | L0.1 | 合作参照同时更深更高（−18.0~+7.6 vs 对抗 −8.9~+0.6） |
| 生成器在舒适维度制造可复现退化 | L1.1 / L1.10 | 同一案例重复；案例级 n=2，最小可达 p=0.5 |
| random 更平顺（−2.49） | L1.3 / L4.1 | 那些运行自车未动，jerk≡0 |
| 单位里程 rms jerk 是抗混淆口径 | L28.7 | 代数分解：`ratio ≡ jerkfactor × 进度赤字`；log(ratio) vs log(里程) 相关 −0.865 |
| 结构化阻挡显著高于随机动作（p=0.0079） | L28.8 / L28.9 | 去掉速度项后 p=0.4375；且原检验与配对设计不符 |

### 3.3 尚未完成的硬缺口

三项**都需要扩展框架能力**，不是再跑几次实验：

1. ~~多自车策略~~ **已解除（第 36 轮）**：`behavior` 现为显式实验因子，
   白名单 `{normal, cautious, aggressive}`，每跑写入 `result.policy` 与 manifest；
   变体用 `scripts/make_policy_variant.py` 构造（自动重算内容指纹与 policy 块）。
   端到端已验证 aggressive 变体跑通（`configuration = official_defaults_aggressive`，
   `source_sha256` 不变）。**首批观察**：cautious 变体无法到达停止门控
   （`场景未到达周期起点`），说明可达性本身依赖自车策略。
2. **≥60 s 曝光**：当前所有运行是 4–12 s 窗口，而碰撞率在领域中是整条路线的统计量。
3. **可构造的碰撞**：第 32 轮实测，最近前车距离下限 + 自车恒从静止起步 ⟹ 不存在足够相对速度的
   闭合过程，碰撞在几何上不可发生。因此"碰撞率饱和"应读作**"该 harness 在设计上不产生碰撞"**。

### 3.4 外部评估

第 28 轮两位独立审稿人（统计与内部效度、定位与新颖性）的结论：

- R1（统计）：**major_revision**。已按其意见撤回主结果、改正检验、补通道阳性对照。
- R2（定位）：**reject**，但明确指出"现在就是一篇强的 workshop 论文"，
  且给出唯一还剩下的"真正非显然"的东西——§2.0 的推导表与 §2.0.1 的横向缺陷。二者均已提升为一等结果。

## 4. 如何继续

```text
# 读现状
docs/process_records/PAPER_SKELETON.md        论文骨架（19 章，约 19k 字）
docs/process_records/EXPERIMENT_LEDGER_FULL.md 全量台账（125 条）
docs/process_records/EXPERT_PANEL.md          专家角色定义（派活时用）

# 复算一切
python -X utf8 scripts/preflight.py
python -X utf8 -m unittest discover -s tests -q
python -X utf8 scripts/check_consistency.py
python -X utf8 scripts/ledger.py --list

# 继续迭代的入口
python -X utf8 scripts/ledger.py --add --id L36.x --hypothesis ... --verdict ...
```

**继续迭代时的两条铁律**（由 36 轮的 45 条推翻总结）：

1. **独立单位是案例，不是运行重复**（按运行做的检验会给出合法外观的假显著性，实测 p=0.001）。
2. **每条主张都要能被另一种形式的证据复核**——统计、图像、文献、代数，正常流程往往只用其中一种，
   而 36 轮里每一次主张缩小都由"换一种证据形式"触发，没有一次是靠多跑几次完成的。

## 5. 环境

- Python：`C:\SoftWare\MiniConda\envs\chat_carla\python.exe`（3.10.21，必须；vendor 客户端是 cp310）
- CARLA：`C:\SoftWare\Carla-1.0\CarlaUnreal.exe -carla-rpc-port=2100 -quality-level=Low -RenderOffScreen`
- **会话结束时已关闭 CARLA**（本轮验证扫描不需要服务端）

## 6. 转向：以主车失败为目标的生成器（进行中）

原目标（生成危险场景并发现主车缺陷）与已交付的"指标批评"不是同一件事。转向已开始。

**已完成**
- 自车策略成为显式实验因子（三档白名单、每跑写入 provenance、变体构造器）——第 36 轮
- 自车初速 `initial_speed`（0–30 m/s，默认 0）与几何边界放宽——第 37 轮

**下一步（阻塞点，必须先做）**
1. **让周期阶段之前的失败成为一等结果**。当前结果写出与周期会话绑定：主车若在进入周期阶段前
   就碰撞或卡死，跑批会抛「场景未到达周期起点」并把证据丢弃。生成器要"产出失败场景"，
   就必须能报告 prefix 阶段的失败（写出 `phase=prefix`、`collision`、`stop_reason`）。
2. 失败判据从代理指标换成**主车失败 + 场景仍可解**（`avoidability.required_deceleration_mps2`
   与物理极限比较）。不可解的碰撞是无效测试。
3. 搜索取代采样：以"是否失败"为目标做参数搜索，而不是随机配方。


---

# 附：转向「有价值测试场景生成器」的最终状态（第 20 轮）

> 本节记录第 36 轮收口之后、按用户主线（有价值 = 合格策略可解 ∧ 当前主车失败）转向的 20 轮工作。
> 前面各节描述的是转向前的"指标批评"阶段，其结论未被推翻，但不再是主线。

## 1. 判据（已成代码，可验收）

`scenario_evo/value.py`，schema `scenario-value-v1`：

    valuable = 主车失败（运行时事件） ∧ 完美驾驶员可解（v²/(2d) ≤ 8 m/s²） ∧ 物理自洽（横向 a ≤ 3 m/s²）

- **失败只用事件**：碰撞 / 红灯越线 / 卡死。severity、RSS、TTC、jerk 完全不参与（有测试锁定）。
- **可解性**：完美驾驶员 = 零反应延迟 + 物理极限内制动，判定时刻取**对手机动开始的瞬间**。
- **物理自洽**：优先用仿真真值（`npc_accel_world` 在对手自身航向正交轴上的分量），
  缺字段时退回 `npc_lateral_m` 差分，再退回位置反算；取不到时如实返回 unknown 而非默认通过。

## 2. 产出

| 项 | 数值 |
| --- | --- |
| valuable 场景 | **28** |
| 互不相同的缺陷签名 | **6** |
| 缺陷类别分布 | actuation_limited 居多，decision_limited 3 个状态 |
| 所需减速度 | 1.88–4.37 m/s²（极限 8，余量 3.6–6.1） |
| 判定间距 | 6.02–13.55 m |
| 复现性 | 同配置连跑 3 次判定一致 |
| 单测 | 207 项通过 |
| 台账 | 190+ 条 |

产物：`outputs/defect_report/defect_report.json`（逐场景缺陷卡片，含类别与建议）、
`outputs/coverage_report.json`（覆盖度量）、`outputs/cutin_map/`、`outputs/trigger_at_sweep/`。

## 3. 结构性结论（跨 411 个归档运行、9 个族验证）

> 对该自车策略，**只有横向侵入型危险能造成碰撞**。
> 纵向族（跟车急刹、队列、汇入、静止车）即使 165 次运行也一次未撞。

原因：地图限速把主车峰值限制在约 7.5 m/s，而 car-following 行为足够保守，
总能停在 3.5–6 m 外；只有横向插入把间隙压到 3–7 m 才突破其能力。

## 4. 有效难度轴

`trigger_at_s`（危险开始时刻）是唯一被证实有效的连续旋钮：
判定间距随它单调变化 23.83 → 18.21 → 12.68 → 6.97 → 1.41 m。
碰撞只发生在窄窗口（本轮实测 gap ≈ 12.7 m）。

## 5. 未完成（已确认的缺口）

1. **只有一族危险源**。行人族（`pedestrian_cross`）已恢复族定义、walker 控制与类型守卫，
   能完整跑完，但重放归档案例时 0 碰撞、行人横向加速度 11.1 m/s²（非物理）→
   **「行人横穿能产出有价值场景」未证实**。
2. **难度窗口窄**，且 `warmup_s` 与 `trigger_distance` 的实际耦合只部分厘清。
3. **6 个签名中有 12 例族名未解析**（案例文件与运行目录的层级不一致），
   不影响判定，但覆盖报告的分类统计不完整。

## 6. 如何复算

    python -X utf8 scripts/preflight.py
    python -X utf8 -m unittest discover -s tests -q          # 207 项
    python -X utf8 scripts/defect_report.py                  # 缺陷卡片
    python -X utf8 scripts/coverage_report.py                # 覆盖度量
    python -X utf8 scripts/repeat_check.py --case <case> --repeats 3   # 复现性
    python -X utf8 scripts/trigger_at_sweep.py               # 难度轴（需 CARLA）
    python -X utf8 scripts/ledger.py --list                  # 台账
