结论优先
当前判据主干（事件失败 ∧ 物理可解 ∧ 运动学自洽，且 search_guidance 与 verdict 严格隔离）方向正确、工程实现扎实，但有三个硬伤导致现有结论站不住：（1）admissible_solvability 把邻道切入前的纵向间距当成同车道“跟车过近”，导致全部 7 个 self_induced_unavoidable 归因失真；（2）cutout_reveal 6/6 次运行全是 invalid_unphysical，不能据此下“主车不敏感”的结论；（3）results/coverage_report.json 混入了 11 条 family: null 重复/历史记录，虚增了 4 个 "?" 签名。下一轮应先修判据与报表口径（P0），再补边界稳定性与跨策略相图（STATUS.md 候选 D 优先于 A/E）。
问题清单
[P0] 判据与归因层面（本轮必须修）
[P0-Q1] 判据常数（actuation_lag_s=0.2、admissible_speed_limit_mps=7.5、admissible_min_headway_s=1.0）缺乏依据 → 位置：scenario_evo/value.py:20-34、:158-166、:706-722 → 建议改法：选 (b) + (a) 组合，不要选纯 (c)。
先做文献锚定：actuation_lag_s = 0.2 s 可锚定液压制动建压滞后（常见 0.15–0.30 s，如 ISO 15622 / AEB 测试文献）；admissible_speed_limit_mps 不要硬编码 7.5 m/s，应改为从仿真地图/场景配置读取路段限速（若 Town10HD_Opt 限速为 30 km/h ≈ 8.33 m/s 或 27 km/h = 7.5 m/s，需在配置中显式记录）；admissible_min_headway_s 锚定交通法规或 ISO 15622 / RSS 常见时距（通常 1.0–1.5 s）。
再补离线敏感性扫描（0 CARLA 预算）：直接对已有 606 次运行（或 results/ 下的 trace）离线重算 evaluate_result，将 actuation_lag_s 扫 [0.1, 0.2, 0.3] s、decel_mps2 扫 [6.0, 8.0, 9.0] m/s²、admissible_min_headway_s 扫 [0.8, 1.0, 1.5] s，报告 valuable 总数、缺陷分类占比和边界点是否漂移。（推测：由于现有 decision_limited 样本的 required_decel 多在 0.3–3.5 m/s²，远低于 8.0 m/s²，整体判定应较稳健，但 gen_normal_t7.5 的 3.939 m/s² 紧贴 4.0 阈值可能会跨类，需由执行方实测确认。）
[P0-Q2] self_induced_unavoidable 存在邻道误判与接近速度口径不一致两个实现缺陷 → 位置：scenario_evo/value.py:407-417、:706-752，及实证 results/coverage_report.json:85-93、:259-269、:343-353、:403-437、:523-533、:631-641 → 建议改法：
实锤问题 1（邻道误判为跟车过近）：results/coverage_report.json 中全部 7 个 self_induced_unavoidable 都来自 cut_in。以 gen_normal_t8.143（coverage_report.json:259-268）为例，ego_v = 7.355 m/s < 7.5（未超速），gap = 1.414 m，被 value.py:733 的 tailgating = gap_m < v_adm * t_min - 0.2 判为“跟车过近”。但在 cut_in 触发前，对手位于邻道，自车对邻道车辆并无保持 1.0 s 纵向跟车时距的义务；把对手贴身切入（纵向净距 1.4 m）归因于“主车自致不可避”在物理与法规上都站不住。
实锤问题 2（接近速度口径不一致）：evaluate_result（value.py:389-393）用轨迹投影接近速度 closing_override=projected 判 actual_solvable，但调用 admissible_solvability（value.py:407-409、:726-727）未传 closing_override，退回 ego_v - opp_v（标量相减），对横穿行人等非同向目标会系统性低估需求减速度。
具体改法：
仅当对手在 onset 前已处于同车道（例如 abs(lateral_offset) < 0.5 * lane_width）时，才启用 tailgating 反事实（提升 g_adm）；对邻道切入，只允许检查 speeding（使用地图限速 v_limit），不可把邻道纵向距离当跟车过近。
将参考状态绑定为外部标准（地图限速 + 法规同车道时距），并在 admissible_solvability 中统一使用投影接近速度口径（按 v_adm - v_opp_longitudinal 计算，而非标量速度相减）。
若修正后 cut_in 的这 7 例回退为 invalid_unavoidable，请如实接受——宁可减少 7 个 valuable，也绝不留审稿人一击即破的伪归因。
[P0-Q3] decision_limited / actuation_limited 分界 4.0 m/s² 与 0 样本处置 → 位置：scenario_evo/value.py:666、:669-703，results/coverage_report.json:295-305 → 建议改法：不要为凑样本而下调 4.0 m/s²。
4.0 m/s² 与 RSS 最小合理制动 / ISO 15622 常规-紧急过渡带基本一致，需将 value.py:666 的注释从“half the emergency limit”改为明确文献引用（如 Shalev-Shwartz et al. RSS 或 AASHTO/ISO 制动分级）。
0 样本的主因是采样未加密窄带：bench_cutin_guided.json:194 在 t=7.5 处已达 a_req = 3.939 m/s²，而 bench_cutin_grid.json:270 在 t=8.143 处跳到 13.354 m/s²，中间 [7.5, 8.0] 未二分加密。建议在 cut_in 的 [7.5, 8.0] 补 4–6 点验证是否存在 actuation_limited 窄带；即使真实数量很少，论文中应正面论述为“该 ADS 的缺陷高度集中在 decision_limited（低减速度需求下仍碰撞），暴露的是感知/决策盲区而非执行极限”，这比凑出均匀分布更有说服力。
[P0-Q4] 失败判据是否纳入“对手紧急制动 / 主车抢行” → 位置：scenario_evo/value.py:249-271 → 建议改法：坚持 verdict 只认碰撞与明确交通规则违反（红灯越线），不将“对手紧急制动”纳入失败判据。
理由：在 CARLA 场景生成中，背景车脚本/IDM 行为由测试方构造，把对手制动算作主车失败会破坏红线 2（零假阳、避免代理指标污染）并引入循环定义。
折中方案：若需刻画“险象环生但未撞”，可作为独立的次级报告指标（near-miss / opponent_hard_brake 诊断字段）记录在 report.py 中供分析，严禁改变 ego_failed 或 verdict。
[P0-额外发现] cutout_reveal 结论与数据矛盾（6/6 全为 invalid_unphysical） → 位置：results/search_1d/cutout_reveal_los.json:21-63、:84,111,138,165,192,219，对比 STATUS.md:48-59 与 docs/rounds/ROUND_01.md:120-126 → 建议改法（回答 Q5）：
cutout_reveal_los.json 中 6 次运行的 a_lat 分别为 3.610 / 3.328 / 9.191 / 10.137 / 3.661 / 3.195 m/s²，全部超过 3.0 m/s² 红线，判定全部为 invalid_unphysical。目前一次物理有效的 cutout_reveal 实验都没有，因此不能按 Q5(a) 直接归档为“主车对该机制不敏感”。
对 Q5 的选择：先修遮挡车闪避轨迹使其满足 a_lat ≤ 3.0 m/s²（物理合法），在合法前提下重跑 1 组（约 5–6 次仿真）；若物理合法后仍 0 碰撞，选 (a) 如实报告为“BehaviorAgent 对同车道 >12 m 静止目标敏感、对该机制不敏感”并归档，不要按 (b) 强行调参凑碰撞。
[P0-额外发现] coverage_report.json 存在未归属/重复记录污染多样性指标 → 位置：scenario_evo/report.py:51-77、:102、:168-171，results/coverage_report.json:95-103、:175-233、:535-629、:703-737 → 建议改法：
rendered_demos/、gt_check/、regression_gt/ 下有 11 条记录因缺少 recipe.family 被标成 "?"，且因缺少 content_hash 退回按路径去重（report.py:168），导致 18 个互异签名中混入了 4 个 "?" 伪签名，同时 rendered_demos 与主搜索结果重复计入 68 个 valuable。
改法：在 generate_reports 中排除 rendered_demos/ 等演示副本目录，或在 _resolve_case 无法解析 family / content_hash 时将其单独列为 unattributed，不得计入 distinct_signatures、Shannon 熵和 Chao1。顺带修正 report.py:6-7 注释（写着 9 族×3=27，实际已是 10 族×3=30）。
[P1] 实验与统计层面（本轮或下轮补齐）
[P1-Q6] 边界稳定性与仿真确定性必须实测验证 → 位置：scenario_evo/generator.py:294-359，实证 results/search_1d/bench_cutin_guided.json:104,170-228 vs bench_cutin_grid.json:94,296 vs policy_normal.json:102-120 → 建议补跑：
证据：即便在同版本 scenario-value-v2.0 下，bench_cutin_guided.json 与 bench_cutin_grid.json 在同一 t=3.0 的 gap_m 为 23.816 vs 23.779，在 t=9.0 的 required_decel 为 13.918 vs 12.545；而 policy_normal.json 在 t=7.5 通过、t=9.0 碰撞，与 bench_cutin_guided.json 完全相反（需确认两者是否因模板/预热不同，还是仿真随机性翻转）。
结论：6 次 repeat 非常值得，必须跑。建议对 2D 相图或 1D 关键边界（如 cutin_online 12.500 / 12.562 m 和 queue_occupy 15.438 / 15.500 m）两侧各跑 3 次独立 repeat，记录翻转率与 gap_m / a_req 标准差，并据此把论文中宣称的边界精度从 0.062 m 修正为“实测稳定区间宽度”。（另：ROUND_01.md:28 的“确定性 solver”措辞需核对并降级为“固定步长同步模式”，避免过度承诺。）
[P1-Q7] Shannon / Chao1 指标处置 → 位置：scenario_evo/report.py:110-130、results/coverage_report.json:55-62 → 建议改法：选 (c) 两者并列，但主次调换。
以本体槽位覆盖率（L1：族 × 缺陷类）+ 累计签名发现曲线（discovery curve & AUC）作为主指标；Shannon 熵和 Chao1 降为辅助指标，并明确标注“借用生态学估计量刻画离散签名分布均匀度与长尾未采样下界”。
注意：report.py 必须先修掉上述 "?" 签名污染，否则 Chao1 会因 singleton (f1) 虚高而严重失真。
[P1-额外发现] 物理一致性未检查对手纵向减速度 → 位置：scenario_evo/value.py:390-393、:565-586 → 建议改法：
motion_consistency 的真值分支（value.py:573-586）只检查了横向加速度 ≤ 3.0 m/s²，evaluate_result（value.py:390-393）从未传入 opponent_decel_mps2。对 brake_then_merge 和 queue_occupy 这类含前车急刹的场景，建议补充检查对手纵向减速度 ≤ 8.0 m/s²，防止出现“前车 20 m/s² 瞬停”的伪有效场景。
[P1-额外发现] guided vs grid vs random 单次 8 步对比数据不足以支撑搜索优势 → 位置：results/search_1d/bench_cutin_guided.json:14-19、bench_cutin_grid.json:14-20、bench_cutin_random.json:14-20 → 建议补跑：
当前 bench_cutin_random.json（单 seed=42）产出 4 valuable / 3 signatures / step 1，反而高于 guided（3 valuable / 2 signatures / step 4）。若论文要对比搜索策略，必须至少跑 3–5 个随机种子的 random 基线并报告均值±标准差，且对比指标应突出 guided 的核心优势——边界定位分辨率（boundary localization error），而非单纯比 valuable 个数。
[P1-候选方向排序] 针对 STATUS.md 第 4 节 A–E 的建议优先级：
先修 P0（admissible_solvability、报表去污、cutout_reveal 物理合法化复验、离线常数敏感性）；
第一顺位 D（跨 cautious / normal / aggressive 跑同一套 2D 相图）：这是论文最具区分度的实验证据，直接证明框架能刻画不同 ADS 策略的安全边界偏移；
第二顺位 Q6 边界 repeat + 多 seed random 基线；
第三顺位 C（完成物理合法验证后对 cutout_reveal 归档）；
第四顺位 A/E（若时间允许再补 1 个新族如 stopped_vehicle 或换 1 张地图复验关键边界）。
[P2] 论文表述与结构层面
[P2-Q8] 核心 Claim 与 Abstract 措辞 → 位置：docs/rounds/ROUND_01.md:140-143 → 建议措辞：
在无外部 SOTA 横向对比的前提下，不要把核心贡献写成“搜索效率超过现有生成器”，而应定位为“面向物理可解性与运动学自洽性的测试场景价值判据 + 自适应边界刻画框架”。
可直接放入 Abstract 的稳健措辞：We present a physics-grounded scenario evaluation and boundary-discovery framework that isolates algorithm-attributable ADS failures from physically unavoidable or kinematically inconsistent simulations via dual-branch (braking and steering) solvability and envelope verification. Across five interactive urban scenario families in CARLA, our criterion filters out [X]% unphysical/unsolvable runs and, combined with adaptive 1D/2D boundary search, characterizes distinct failure phase boundaries across ADS behavior profiles under tight simulation budgets.
所需数据支撑：(1) 清洗去重后的 606 次运行过滤漏斗（unphysical / unavoidable / not_a_failure / valuable 精确占比）；(2) 离线判据常数敏感性表；(3) 关键边界 3× repeat 稳定性数据；(4) 跨 cautious / normal / aggressive 的 1D/2D 相图对比；(5) 多 seed 的 guided vs grid vs random 边界定位误差对比。
[P2-Q9] 论文 7 节骨架与最薄环节诊断 → 位置：docs/rounds/ROUND_01.md:145-148 → 建议结构：
Introduction：指出现有基于代理指标（TTC/RSS）或纯碰撞计数的场景生成会把“物理不可避/对手超物理包络”混入缺陷，引出“可解 ∧ 物理自洽 ∧ 事件失败”价值定义。（必备图：Fig.1 概念对比图——无效超物理 vs 物理不可避 vs 有价值缺陷）
Related Work：基于搜索的场景生成、代理安全指标局限、形式化/物理可解性（RSS/可达集）。
Physics-Grounded Scenario Value Criterion：事件失败判定、onset 定义、制动+转向双路径可解性、合规参考反事实（修完 P0 后）、真值加速度运动学一致性、缺陷归因。（必备表：Table 1 物理包络常数与文献来源）
Adaptive Boundary Search & Coverage Reporting：1D 引导二分 + 2D 耦合相图搜索、引导与判定严格隔离架构、三层覆盖度报表。（必备图：Fig.2 系统流水线与隔离架构图）
Experimental Setup：CARLA 1.0 + Town10HD_Opt、10 族本体定义、主车策略矩阵、实验预算与统计口径。（必备表：Table 2 场景族本体与参数轴总览）
Results & Analysis：
6.1 判据过滤效果与典型缺陷诊断（必备图：Fig.3 现有 diag_*.png + carla_strip_*.png 组合图）
6.2 1D 失败边界与跨策略画像对比（必备表：Table 3 各族边界与 repeat 稳定性；Fig.4 三档策略边界偏移图）
6.3 2D 耦合相图分析（必备图：Fig.5 现有 phase2d_*.png，建议补跨策略对照）
6.4 搜索策略对比与判据常数敏感性分析（必备图/表：Fig.6 多 seed 发现曲线与边界误差；Table 4 常数 ±50% 敏感性表）
Discussion, Limitations & Conclusion：如实讨论单地图/单主车架构局限、走廊宽度常量近似、cutout_reveal 不敏感结论与跨 ADS 迁移方向。
当前数据最薄的三处：(1) 6.4 节（缺多 seed random 对照、缺判据常数敏感性表、缺边界 repeat 稳定性）；(2) 6.2/6.3 节的跨策略 2D 相图对比（目前 2D 相图只有 normal 档）；(3) 5 节的泛化性（单地图/单车型/单 ADS，若不补 E 则必须在 Limitations 诚实收口）。
不要做的
不要为了消灭 actuation_limited = 0 去下调 COMFORTABLE_DECEL_MPS2 = 4.0，也不要为了凑 valuable 数量去放宽 3.0 m/s² 横向加速度红线。
不要把“对手紧急制动”或任何代理指标（TTC/RSS/jerk/min_clearance）塞进 failure_from_events 或 verdict；保持 search_guidance 与 evaluate_result 的绝对隔离。
不要在 cutout_reveal 上为了撞车而把闪避做成超物理瞬移；先保 a_lat ≤ 3.0 m/s²，合法后仍不撞就诚实归档为阴性结论。
不要在本轮急于把 10 个场景族全部写满或换多套外部 ADS；先补齐 P0 判据修正、数据清洗、边界 repeat 和跨策略 2D 相图（候选 D），把现有 5 族的证据链打牢。
不要把 outputs/ 中 rendered_demos/、gt_check/ 这类历史/演示目录混入主覆盖度统计；统计报表只扫描口径统一的正式实验目录。