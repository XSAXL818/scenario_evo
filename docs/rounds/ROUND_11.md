# ROUND 11 —— P2-M1：SUT 抽象与执行层解耦

**日期**：2026-12-05
**CARLA 预算**：2 次（规格允许上限），结果在新目录 `results/p2_smoke/`
**红线遵守**：`results/` 与 `outputs/` 既有文件**零改动**（`git status` 仅显示新增 `results/p2_smoke/`）

---

## 1. 交付物

| 文件 | 状态 | 说明 |
|---|---|---|
| `scenario_evo/sut.py` | **新增** | `SUTAdapter` + 4 适配器 + 工厂 + 纯几何函数 |
| `tests/test_sut.py` | **新增** | 25 项单测（无需 CARLA） |
| `scenario_evo/suite_runtime.py` | 改 | 4 处挂载点改为 `sut.reset/step/done`；`policy_spec` 与 `filter_occluded_vehicles` 迁出并保留导出 |
| `scenario_evo/generator.py` | 改 | `sut_name` / `sut_kwargs` 参数 + `_sut_spec()` |
| `scenario_evo/suite_domain.py` | 改 | `validate_case` 策略白名单改为注册表 `SUT_NAMES` |
| `scenario_evo/campaign.py` | 改 | `search --sut` / `--sut-kwargs` |

---

## 2. 架构

```
SUTAdapter (sut.py)
  spec()                                   # 无 CARLA 的溯源字典
  reset(ego, world, carla_map, plan, case)
  step(t, ego, world, actors_by_id) -> VehicleControl
  done() -> bool

CarlaBehaviorSUT(behavior, perception, target_speed_kph=None, ignore_speed_limit=False)
SpeedingBehaviorSUT(target_speed_kph=90.0, behavior="aggressive")     # name=SpeedingBehaviorAgent
LatAwareBehaviorSUT(..., lat_dist_trigger_m=4.2, lat_vel_trigger_mps=0.35,
                        long_window_m=(0.0, 22.0), brake_level=0.85)  # name=LatAwareBehaviorAgent
CallableSUT(name, step_fn, done_fn=None, reset_fn=None, config=None)
```

**溯源不变量（已验证）**：`CarlaBehaviorSUT` 默认参数下 `spec()` 与历史
`policy_spec(behavior, perception)` 在 3 档 x 2 感知模式共 **6 种组合上完全相等**
（键集合、取值、`source_sha256` 均一致）。因此 v1 全部历史用例可原样重放。

非默认适配器的 `source_sha256` = `sha256(agents_digest + sut_self_digest)`，
其中 `sut_self_digest` 是 `sut.py` 自身内容哈希；配置参数（`target_speed_kph`、
阈值等）作为独立字段写入 `spec()`。`run()` 用**全字典比较** `case["policy"] != sut.spec()`，
因此改配置同样会被拒绝，不会出现"代码没变、行为变了"的静默混跑。

---

## 3. 挂载点改造（4 处，与评审核对一致）

| 原行为 | 改造后 |
|---|---|
| L589 直接 `BehaviorAgent(...)` + L590-601 LOS 补丁 | `sut.reset(ego, self.world, self.map, plan, case)`，LOS 滤镜已迁入 `CarlaBehaviorSUT.reset()` |
| L876 `agent.run_step()` | `sut.step(t, ego, self.world, by_id)` |
| L1053 / L1135 / L1235 `agent.done()` | `sut.done()`（4 处，含 `termination.agent_done`） |
| L444-448 `policy_spec` 校验 | `sut = sut_from_policy(case["policy"])`；`self.policy = sut.spec()` 后做全字典比对 |

`run()` 新增 `sut=None` 形参；`policy_spec()` 与 `filter_occluded_vehicles` 的函数名、
签名、返回值保持不变（改为从 `sut.py` 导入后转出），`tests/test_policy_factor.py` 等
既有导入路径全部有效。

---

## 4. `behavior_agent.py` 限速覆写：实测发现与实现细节

**关键发现（先读代码后确认）**：`BehaviorAgent._update_information()` **每帧**执行

```python
self._speed_limit = self._vehicle.get_speed_limit()   # 每次都重新读地图限速
self._local_planner.set_speed(self._speed_limit)
```

因此"只设一次 `_speed_limit`"会被下一帧立刻覆盖；且巡航速度取
`min(self._behavior.max_speed, self._speed_limit - self._behavior.speed_lim_dist)`，
而三档预设 `max_speed` 分别为 40 / 50 / 70 km/h —— 想跑 90 km/h 必须**同时**抬高 `max_speed`。

`CarlaBehaviorSUT.reset()` 因此做三步覆写：

1. `agent._behavior.max_speed = max(max_speed, desired_kph)`
2. `agent._behavior.speed_lim_dist = 0.0`
3. 包装 `agent._update_information`：先调用原实现，再把 `_speed_limit` 写回目标值、
   `_local_planner.set_speed(desired)`、`_look_ahead_steps = int(desired/10)`

`_desired_limit_kph()`：`target_speed_kph` 优先；`ignore_speed_limit=True` 且未给目标时取 120 km/h；
默认（两者皆关）返回 `None`，即**完全不介入**，行为与 v1 逐字节一致。

**实测验证**（见 §6 冒烟 2）：目标 90 km/h 时实测峰值 **24.911 m/s = 89.7 km/h**，
确实越过 `Town10HD_Opt` 的 40 mph（64.4 km/h）挂牌限速。

---

## 5. 单元测试

```
Ran 282 tests in 3.44s — OK
```

- 原 **257** 项全部通过（`policy_spec` 一致性、LOS 遮挡过滤等历史断言无一破坏）
- 新增 **25** 项 `tests/test_sut.py`：
  - 默认 `spec()` 与 legacy 在 6 种组合下相等；模块级 `policy_spec` 一致；`suite_runtime` 仍导出旧名
  - 覆写后指纹变化并含 `sut_source_sha256`；三个适配器 name 互斥；哈希跨实例稳定；全字典可区分参数差异
  - `detect_lateral_intrusion` 九项：向内触发 / 向外不触发 / 后方不触发 / 超纵向窗口不触发 /
    横向过远不触发 / 横向速度过慢不触发 / 横向距离边界（4.2 含、4.21 不含）/
    横向速度边界（0.35 含、0.34 不含）/ 自定义窗口生效
  - `make_sut` 分派与未知名报错；`sut_from_policy` 往返一致；`CallableSUT` 委托与校验
  - `filter_occluded_vehicles` 迁移后行为不变（遮挡触发 / 横向偏移后解除）

---

## 6. CARLA 冒烟（2 次，规格上限）

结果文件：`results/p2_smoke/smoke.json`

### 冒烟 1：`LatAwareBehaviorSUT` @ Corner B `(16.0, 4.5)`

| | 结果 |
|---|---|
| SUT | `LatAwareBehaviorAgent`（`brake_level=0.85`） |
| `valid` | **True** |
| 碰撞 | **False** |
| 判定 | `not_a_failure` |
| 最小净距 | **+6.114 m** |
| **v1 基线（`normal`）** | **5/5 碰撞，净距 −0.476 … −0.597 m** |

**这是闭环"发现缺陷 → 修复 → 重测"的第一次真实闭环**：同一个格点、同一台车模、
同一套判据，仅替换 SUT 就从"稳定碰撞"变为"安全通过 6.1 m 余量"。

### 冒烟 2：`SpeedingBehaviorSUT(target_speed_kph=90.0)` 限速突破验证

| | 结果 |
|---|---|
| SUT | `SpeedingBehaviorAgent` |
| 挂牌限速 | 17.8816 m/s（64.4 km/h，40 mph） |
| **实测最高自车速度** | **24.911 m/s = 89.7 km/h** |
| 是否越限 | **是** |
| `valid` | True |

这解除了 v1 的结构性限制：`self_induced_unavoidable` 此前恒为 0 是因为
`BehaviorAgent` 从不超速，现在具备可触发该缺陷类的 SUT。

---

## 7. 未做（按规格刻意保持最小侵入）

- 未拆 `suite_runtime.py` 里的 NPC 剧本逻辑（避免一次改动过大、便于评审）
- 未改动任何 `results/` / `outputs/` 既有文件；未重跑 v1 数据集
- `CallableSUT` 无法从 `policy` 字典重建（`sut_from_policy` 会明确报错，提示显式传 `sut=`）

---

## 8. 下一步建议（等裁决）

1. **用 `SpeedingBehaviorSUT` 跑一轮 `cut_in` / `cutin_online` 搜索**，实测能否填充
   `self_induced_unavoidable`（预计会触发，因 ego 可超限速 40%）。
2. **用 `LatAwareBehaviorSUT` 对 v1 的 48 个 valuable 场景做批量重测**，
   量化"修复层能消除多少既有缺陷"——这是论文最具说服力的闭环证据。
3. 按 §7.3 继续 `cut_in_fast` 族与 2D 几何升级。
