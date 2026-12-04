# 背景车互撞核查与触发诊断（2026-11-20）

## 更正与原因

用户指出真实 LLM 视频中两辆背景车互撞。旧运行器仅给 ego 安装碰撞传感器，`collision=false` 实际只代表未记录 ego 碰撞；此前“无碰撞”的全场表述不准确。原结果不改写，所有旧多车记录应按缺少背景碰撞监测理解。

增加每辆 NPC 的碰撞传感器后重放原 `multi_vehicle_llm_v2/cases/case_000003/scenario.json`：约 4.95s，lead 与 merging 发生接触，ego 未碰撞。证据 `outputs/multi_vehicle_original_npc_collision_audit.json`。428 条回调含双方与持续接触，不代表 428 次独立事故。新有效性规则将其记为非预期背景碰撞，无效，不计入 ego 失效。

原因链：LLM 给出了较快侧车（9.6m/s）、强前车制动（0.82）及短延迟（0.35s）；程序模板让侧车持续跟踪目标速度和切入路径，没有背景车跟车/避碰，校验器也只检查初始间距。模型参数暴露冲突，执行器与有效性检查缺失是框架应负责修正的问题，不能简单归为 LLM 输出格式错误。

道路事故可以是合理的二次事故测试前提，但应在场景意图中显式描述预期事故、触发与自车评价边界。当前模板意图是侧车切入前车后方，不包含背景互撞；不能事后将执行缺陷改称创新场景。

## 实现

- 每个背景车辆安装碰撞传感器，记录发起角色、对方 id/角色及时间；区分 ego_collision、background_pair_collision、any_collision。兼容字段 collision 保持 ego-only 并明确 scope。所有 NPC 撞非 ego 对象在当前模板中视为无效。
- 编译新案例显式写入 npc_safety 及内容指纹。旧案例缺此字段时保持 off，便于复核原问题；监测仍开启。guard 只约束 NPC，不改 ego。当前为直线路径的保守停止距离包络：最小间距 3m、反应假设 0.6s、减速度假设 4m/s²，必要时背景车制动。切入前也预留目标车道前车的制动空间，不保证所有动力学条件下绝对安全。
- 避碰会改变实际 NPC 速度，作为执行语义记录，不能当作生成参数未被干预。切入跟踪前视从 6m 缩为 1.5m，避免车辆还没横移充分就因前车停车而停在车道外。它仍是原型 PID 控制，不是完整换道规划器。
- event_diagnostics 基于每帧实际门槛，记录前置事件、延迟、进度、自车上一帧制动与距离窗口是否出现；区分单个门槛未满足、门槛未同时满足、动作启动但未完成以及剩余时间。该诊断不证明因果根因。
- recipe_preflight 在明确“自车恒速 7.3m/s、忽略加速与响应”的假设下提示追近不足和剩余切入预算；仅为 advisory，不作为硬拒绝或可达性证明。每批保存 preflight，结果与经验卡携带实际诊断，LLM 可据此修复。
- 旧永久库中 8 条多车观察增加 evidence_review，默认不作为生成经验；原始结果与 artifacts 保留。机制统计排除这些条目。review 脚本及 `outputs/background_collision_evidence_review.json` 可审计；这不表示所有 8 例已确认互撞。

## 验证

原参数加入 guard 的工程对照：`outputs/multi_vehicle_guarded_comparison/`。首次不撞但未完成切入，仍记无效；缩短前视后的 `compact_merge_lookahead.json` 完成交互且 any_collision=false。随后 `multi_vehicle_guarded_repeat` 的 3 次均有效，全车无碰撞；录像 `multi_vehicle_guarded_video` 因触发时刻偏移导致切入未完成，但未碰撞，明确保持 invalid。`multi_vehicle_npc_safety_candidates` 是只改 recipe、未重新编译 actor/event 几何的工程尝试，结果不代表所列新参数有效，不入知识库、不用作对比结论。

新真实 LLM 闭环：`outputs/multi_vehicle_diagnostics_llm_v1/`，2 批、每批 1 例、8 次真实 deepseek-flash 请求，接口总计 104,142 tokens。

1. 第一例 lead_speed=9、lead_distance=50，前向间距始终未进入 32m 窗口，诊断 forward_gap_seen=false，整例无效、全车无碰撞；preflight 也提示假设下不能追近。当前只提示，仍允许执行以观察真实结果。
2. 调度器读取诊断后建议降低前车速度并缩短间距。第二例 lead_speed=5.2、lead_distance=36，前车 3.45s 开始制动、4.0s 停车；侧车 3.70s 切入、5.70s 达入道位置阈值。有效，全车无碰撞。
3. `outputs/multi_vehicle_diagnostics_video/case_000002/case_000002.mp4` 录制结果同样有效、全车无碰撞。抽查 5.10s 帧可见背景车保持间隔。
4. `outputs/multi_vehicle_diagnostics_repeat/runs/` 再重复 3 次，均有效、any_collision=false、background_pair_collision=false。

38 项自动测试通过，新增停止包络、诊断不同步、时间不足提醒、旧监测缺失经验隔离。新闭环两例已入库，目前总计 20 条历史观察；其中 8 条旧多车观察默认不参与检索。还导入了 guard 录像未完成案例作修复经验，不能当作有效案例。

## 边界

本次仅验证一个模板的小规模联调，未发现 ego 失效，不证明 LLM 方法优于采样。入道完成目前按横向位置阈值判定，尚未要求姿态对齐/稳定保持；更完整换道完成判据、道路合法性与碰撞责任仍待完善。guard 可能使原本可触发的组合停在切入中途，必须保留无效反馈，不能降低判据掩盖。
