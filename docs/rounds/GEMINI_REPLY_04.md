# GEMINI_REPLY_04 —— 对 ROUND_04 的评审意见（原文归档）

> 由协调者转交。执行方按此逐条落实，本轮**无自主设计**。

## 结论优先

Round 04 的证据链已经非常硬：`(10.0, 7.5)` 的三档统计对比拿到 `0/5 vs 0/5 vs 5/5`
（Fisher `p ≈ 0.0079`），离线回放验证与闭式判据一致率达 **97.8%**（48/48 `valuable`
全部一致，3 例分歧全偏保守），子步锁对照也干净排除了引擎参数幻想。

**两个核心决策**：
1. `cut_in` 速度单位**选 (b) 不修、也不新增 `cut_in_fast`**，把搜索区间收口到 `t ≤ 5 s`
   并在论文写清"低速汇入（3.5 m/s）vs 巡航（7.2 m/s）"物理事实；
2. **补跑 `(16.0, 4.5)` 的三档 × N=5（仅 15 次仿真）**，与 `(10.0, 7.5)` 配对形成
   "谨慎优于常规 + 激进劣于常规"的双向交叉印证主图，随后即可冻结数据转入论文写作。

---

## [P0] 场景语义与回放实现微调

### [P0-Q1] `cut_in` 的 v1 速度单位处置 → 选 (b)

位置：`suite_runtime.py:987-993`、`docs/rounds/ROUND_04.md:148-157`。

理由：(1) 物理上"邻道慢车 3.5 m/s（12.6 km/h）汇入、主车 7.2 m/s（26 km/h）接近"
是完全真实且经典的城市 cut-in 工况，并非物理错误，只是变量单位历史遗留；
(2) `cutin_online` 已覆盖 4.5–7.5 m/s 的同速/中速切入，再拆一个 `cut_in_fast`
只会让 10 族本体显得分裂、像在凑族数。

具体落法：不改物理行为（保住全部 48 个已验证样本），在 `suite_runtime.py:993` 旁显式注释
`params["npc_speed"]` 单位为 `km/h (12.6 km/h = 3.5 m/s)`，将 `cut_in` 的有效搜索区间
收口为 `trigger_at_s ≤ 5.0 s`，并在论文 Experimental Setup 中明确交代该族速度设定。

### [P0-代码核对] `rollout.py:40` 在多车场景下读全局最小净距

位置：`rollout.py:31-51`、`:60-64`。当前 `rollout_min_clearance` 第 40 行读
`row.get("clearance_proxy_m")`（对所有 NPC 取 min 后的值），未用到第 60 行已选出的
`hazard` 角色。在 `brake_then_merge` / `queue_occupy` 等多车场景里，可能混入非碰撞对手的净距。

改法：把 `hazard` 传入 `rollout_min_clearance`，每帧优先取
`((row.get("actors") or {}).get(hazard) or {}).get("clearance_proxy_m")`，缺省回退
`row.get("clearance_proxy_m")`，然后 0 仿真重跑 `campaign.py rollout-check` 确认
97.8% / 48/48 结论不变。同时在论文中精准称其为 **1D longitudinal counterfactual
braking rollout**（不要夸大成完整 2D 包围盒回放）。

---

## [P1] 统计口径与主图设计

### [P1-Q2] 过渡带口径写法 → 两阶段汇报

采用"两阶段汇报"：搜索用 N=1 定位候选边界，关键边界与判别点报
`(p_fail = k/5, min_clr = mean ± sd, N=5)`，**不做 N=5 嵌套二分**。
预算差 3–5 倍而论文边际收益极低。并把 `cautious` 零漂移（`2.381 m` 5 次恒定）
vs `normal` 临近接触时漂移 `0.53 m` 的现象写进分析——证明框架在安全区稳定、
漂移仅集中在接触临界带。

### [P1-Q3] `(10.0, 7.5)` 作为主图 + 补跑 `(16.0, 4.5)`

补跑 `(16.0, 4.5)` 的三档 × N=5（15 次 CARLA）。原因：单报 `(10.0, 7.5)` 容易被质疑
cherry-picking；`(16.0, 4.5)` 恰好是互补的另一端偏移。

主图构图：左半边放三档 2D 相图对比，右半边放两个互补格点的 `N=5` 碰撞率 +
最小净距散点/误差棒 + Fisher 精确检验 `p` 值。花 15 次仿真就能把"单调策略排序
`cautious > normal > aggressive`"钉成铁证。

---

## [P2] 文献注释与论文收尾

### [P2-Q4] Table 1 分级引用落地 → 确认按上轮分级方案直接落地

3 项一手出处：`admissible_speed_limit_mps` / `LANE_WIDTH_M`（OpenDRIVE 实测）、
`opponent_decel_mps2 = 10.0`（µg 轮胎附着极限，Gillespie 1992 / Wong 2008）、
`actuation_lag_s = 0.2` / `COMFORTABLE_DECEL_MPS2 = 4.0`（RSS arXiv:1708.06374）。

其余 3 项（`decel_mps2=8.0`、`lat_accel_mps2=3.0`、`admissible_min_headway_s=1.0`）
使用弱引用（"typical operational/test range referenced in ISO 15622 / ISO 11270 /
Euro NCAP AEB protocols"）+ ±50% 敏感性表兜底。同步更新 `value.py` 注释与论文 Table 1。

---

## 不要做的

1. 不要为了修 `cut_in` 单位而重跑全部历史样本，也不要新增 `cut_in_fast` 族。
2. 不要对所有边界点做 N=5 嵌套二分；只对 `(10.0, 7.5)` 与 `(16.0, 4.5)` 做统计验证。
3. 不要继续折腾 CARLA 1.0 物理引擎参数去追 100% 比特复现。
4. 做完 Round 05 后即可冻结主实验数据，直接转入论文撰稿；若后续有余力，
   再把"缺陷定位 → `LatAware` 靶向修复 → 2D 边界收缩验证"作为 Case Study
   补进第 6/7 节。
