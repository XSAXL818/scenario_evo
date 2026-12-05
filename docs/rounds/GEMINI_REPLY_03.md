结论优先
Round 03 是至今最有含金量的一轮：cutout_reveal 拿到了无懈可击的机制级阴性结论（27.0 m 超物理 vs 27.7 m 必然安全），跨策略 2D 相图打出了 3 处明确偏移，且主动自查出 40% 无效运行与运行间非确定性并撤回 0.062 m 宣称，学术诚信极高。本轮两个 P0 坎的根因已在 scenario_evo/suite_runtime.py 定位：(1) 40% valid=False 是 cut_in 目标点错误锚定在加速逃离的 ego 而非 npc 自身 + horizon=12 s 截断所致，必须修运行器，不能接受 60% 完成率；(2) 非确定性应先锁 substepping 做一次 5-repeat 排查，同时论文正式口径直接转向“边界过渡带 + N=5 翻转率”。
问题清单
[P0] 运行器执行率与非确定性处置（Q1 / Q2，本轮必做）
[P0-Q1] 40%（93/231）运行 valid=False 的根因与修复 → 位置：scenario_evo/suite_runtime.py:369、:980-993 → 建议改法：选 (b) 为主 + 同步放宽 horizon（部分 (a)），严禁选 (c)。
代码根因：suite_runtime.py:980-986 在 cut_in 触发后令 target_wp = self.map.get_waypoint(ego.get_location()).next(4.0)。但 npc_speed = 12.6（km/h ≈ 3.5 m/s）远慢于 ego（7.2 m/s），当 trigger_at_s 偏大（7.5–9.0 s）时，自车以 +3.7 m/s 甩开 NPC，目标点越跑越远、横向转向角迅速衰减，叠加 :369 的 horizon = 12.0 s 截断（repeat_flip_t9.json:18 仅跑 241 帧即结束，触发后只剩 3 s），导致 NPC 永远进不了自车车道。
直接落地的改法（与 cutin_online / brake_then_merge 在 :885 的多车逻辑对齐，改锚定 NPC 自身位置）：Python# scenario_evo/suite_runtime.py:979-987 替换if triggered and not cut_in_entered_lane:    target = transform(straight_target_pose(        case["route"], npc.get_location(), 0.0, lookahead=10.0))    target_wp = SimpleNamespace(transform=target)else:    npc_wp = self.map.get_waypoint(n)    next_points = npc_wp.next(4.0)    target_wp = next_points[0] if next_points else npc_wp同时将 cut_in 模板的 horizon 从 12.0 提升至 15.0（或 max(12.0, trigger_at_s + 5.0)）。旧实验目录保持不动（遵守红线 4），新建目录重跑一组 cut_in 扫描，核实事件完成率。（推测可将 valid 完成率从 60% 拉升至 >90%，需由执行方实测确认。）
[P0-Q2] 运行间非确定性与边界汇报口径 → 位置：scenario_evo/suite_runtime.py:455-459，实证 results/reproducibility/repeat_flip_t9.json:10-57 → 建议改法：先用 5 次仿真做 (c) 排查，最终论文正式口径采用 (a)。
先澄清证据细节：repeat_flip_t9.json 中 5 次新版复跑本身是 0/5 碰撞（未互相翻转），那 1 次碰撞来自旧版运行器归档；但 5 次新版复跑之间 npc_lateral_final_m 仍有 0.19 m 漂移（1.689–1.880 m），min_clearance_m 漂移 0.19 m（0.437–0.627 m），说明 UE5 Chaos 物理引擎在当前设置下确实存在分米级运行漂移。
排查 (c) 的具体改法（成本仅 5 次仿真）：当前 :456-459 仅在 periodic_v2/v3 才设置 substepping，普通运行未锁物理子步。在 suite_runtime.py:456 后统一加入：Pythonsettings.substepping = Truesettings.max_substep_delta_time = 0.01settings.max_substeps = 10   # 确保 0.01 * 5 = 0.05 (dt) 精确整除并用同一 case 复跑 5 次，观察 min_clearance_m 与 npc_lateral_final_m 极差是否收敛到 < 0.02 m。
论文正式口径 (a)：CARLA 1.0（UE5 Chaos）多线程求解通常难以保证 100% 比特级复现。无论 (c) 能否完全消除漂移，论文都应正式采用 (a) 边界过渡带 + N=5 重复翻转率：在临界区两侧各跑 N=5 次，报告碰撞率  与最小净距 ，把边界表述为“从  到  的稳定过渡带宽”。这种写法在 T-ITS / IV / ICSE 中反而比宣称“精确到 0.062 m”更具可信度。
[P0-顺带验证] ROUND_03.md §3.3 直接印证了上一轮提出的“离线轨迹反事实回放器”的必要性 → 位置：docs/rounds/ROUND_03.md:94-113 → 建议动作（0 CARLA 预算）：
§3.3 实测到 t ∈ [7.60, 8.00] 时单帧闭式 a_req = 49–68 m/s² 但主车 min_clr = 1.22–1.33 m 无碰撞，正是因为单帧公式在 onset 瞬间把邻道小净空当成了同车道瞬时阻挡。强烈建议把上一轮给的 scenario_evo/rollout_solvability.py（0 CARLA 成本）先跑一遍现有 231 条正式运行，作为单帧闭式判据的交叉验证附件写进论文。
[P1] 判别性格点统计验证与阴性结论表述（Q3 / Q4）
[P1-Q3] (10.0, 7.5) 判别性格点如何确认非翻转噪声 → 位置：docs/rounds/ROUND_03.md:74-92、:201-203 → 建议补跑：不要盲目在周围撒 16 个单次点，优先对 (10.0, 7.5) 本身做三档 × N=5 次重复（共 15 次仿真）。
理由：在存在运行间非确定性的前提下，单次网格加密仍会被质疑“偶然翻转”；直接对 (10.0, 7.5) 在 cautious / normal / aggressive 各跑 5 次（15 次仿真），若实测为 0/5 vs 0/5 vs 5/5（或 4/5），用 Fisher 精确检验（）就能一锤定音证明该策略差异在统计上显著。若预算宽裕，再对另外两处偏移点 (16.0, 4.5)、(12.0, 6.0) 各补 N=3 次复核。
[P1-Q4] cutout_reveal 阴性结论的可投稿表述 → 位置：docs/rounds/ROUND_03.md:47-72、:205-206 → 建议措辞（中英对照，已加精确前提限定，审稿人无法用“高速/换控制器”反驳）：English (for Results/Discussion): Under our vehicle lateral envelope () and PID lane-change controller at urban cruise speeds (~7.3 m/s), physically consistent occlusion clearing requires an evade trigger gap  (whereas  induces occluder–obstacle collisions with ). At , the ego retains  of sightline clearance () and passes 100% of runs—revealing a structural trade-off in which cutout_reveal cannot simultaneously be kinematically valid and safety-critical for this SUT at low urban speeds.中文要点：不要写成“鬼探头在任何情况下都与物理合法互斥”，而是精准限定为“在低速城市工况（~7.3 m/s）、3.0 m/s² 横向包络与 PID 换道控制下，遮挡车合法清道需要 ≥27.7 m 触发间距，此时留给自车 ≥35.2 m 视距（），导致物理合法性与致险性互斥——反过来证明若不加物理包络门控，生成器极易用超物理闪避伪造假阳性鬼探头缺陷”。
[P2] Table 1 文献引用规范（Q5）
[P2-Q5] Table 1 常数来源的引用策略 → 位置：docs/rounds/ROUND_03.md:210-213 → 建议做法：分级引用，严禁猜测未核对原文的条款号：
必须精确给一手出处（3 项）：
admissible_speed_limit_mps = 17.8816、LANE_WIDTH_M = 3.5 → 直接标明 CARLA Town10HD_Opt OpenDRIVE measured；
opponent_decel_mps2 = 10.0 → 干沥青附着物理极限 （引教材 Gillespie 1992 / Wong 2008）；
actuation_lag_s = 0.2、COMFORTABLE_DECEL_MPS2 = 4.0 → 引公开免费可核对的 Shalev-Shwartz et al. (2017, arXiv:1708.06374)（RSS 模型），并紧跟你们自己的 ±50% 敏感性表。
采用弱引用即可（其余 3 项）：decel_mps2 = 8.0、lat_accel_mps2 = 3.0、admissible_min_headway_s = 1.0 涉及闭源 ISO/NCAP 标准，统一写成 "typical operational/test range referenced in ISO 15622 / ISO 11270 / Euro NCAP AEB protocols"，不写具体子条款号，并在表注强调“关键结论已在敏感性表中验证对参数扰动不敏感”。
不要做的
不要接受 40% valid=False 直接拿 48 个样本去投稿：cut_in 锚定 ego 的目标点逻辑属于明确的实现缺陷，修完仅需几行代码，修后再跑一轮正式目录的数据质量会大幅提升。
不要把大量预算花在 (10.0, 7.5) 周边的单次点密铺上：先做该点三档 × N=5 的统计 repeat（15 次），把“不是噪声”先钉死，再决定是否外扩。
不要为了追求 CARLA 1.0 的 100% 比特级确定性而陷入无限调引擎死循环：锁 substepping 测 1 轮（5 次 repeat）即可，若仍有小漂移直接切入方案 (a) 报告翻转率与 。
不要在未核对 ISO 付费标准原文的情况下在 Table 1 里硬写条款编号；用开源文献 + OpenDRIVE 实测 + 敏感性表组合替代。