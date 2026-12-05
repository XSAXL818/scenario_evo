# ROUND 06 —— 按拍板重排主图 + 第 3 / 6 节草稿

**日期**：2026-12-05
**对应评审**：[GEMINI_REPLY_05.md](GEMINI_REPLY_05.md)
**状态**：主图定稿（中/英双版）；第 3、6 节草稿交付审阅；第 6 节数字已全量自动对账。

---

## 1. 拍板事项落实情况

| 拍板内容 | 落法 |
|---|---|
| 主图改「上 3 + 下 2」满铺 | GridSpec 6 列：上排 3 张各占 2 列，下排 2 张各占 3 列 |
| 修 4 处视觉瑕疵 | 见 §2 |
| `--lang en` 开关 | `campaign.py profile-figure --lang {zh,en}`，已出双版 |
| `cut_in` 上界保留超界告警 | 未改动（`CUT_IN_VALID_TRIGGER_MAX_S = 5.0` 告警保持） |
| 只起草第 3、6 节 | 已交付 `docs/paper/SECTION_03.md`、`SECTION_06.md` |

---

## 2. 主图修补（4 处 + 2 处自查）

| # | 问题 | 处理 |
|---|---|---|
| 1 | 右下角空白 | 上 3 + 下 2 满铺布局解决 |
| 2 | `A` 标注压住标题 | 标注偏移改为 `xytext=(9, -15)`（右下），并留出 y 轴余量 |
| 3 | 碰撞率图缺图例、Fisher 选错比较组 | 补三档图例；文本改为**相邻单调对比**：`A: normal 0/5 vs aggressive 5/5 (p=0.0079)`、`B: cautious 0/5 vs normal 5/5 (p=0.0079)` |
| 4 | 最小净距图缺视觉分层 | A/B 之间加浅灰竖虚线；`y<0` 加极浅红底纹并标注「碰撞区」 |
| 自查 5 | 三张相图各自带图例，`aggressive` 图的图例压住 B 点 | 改为**整图共享图例**，置于总标题下方 |
| 自查 6 | Fisher 文本框被图例遮挡 | 图例移右上、文本移左上、纵轴上限抬至 1.68 |

产出：`figures/main_figure_profiles.png`（中文）、`figures/main_figure_profiles_en.png`（英文）。

---

## 3. 第 3 节草稿要点

`docs/paper/SECTION_03.md`（英文正文 + 中文口径核对表）：

- 3.1 符号与「危险起始帧」定义（动态事件首帧）
- 3.2 仅事件判失败（碰撞 / 红灯），排除全部代理指标与 stuck
- 3.3 投影接近速度 + 双逃逸分支；给出解析阈值 `c* = 23.467 m/s`
- 3.4 车道门控合规反事实，含两处**由实测逼出**的约束（车道归属门控、速度差修正）
- 3.5 物理一致性：横向 3.0、纵向 10.0（区分参考假设 8.0）、行人豁免、中值滤波
- 3.6 判据主公式 + 三分类归因表
- 3.7 1D 纵向反事实回放（明确声明不是 2D 包围盒回放）
- **Table 1**：8 个常量，分级 `[P]` 一手 5 项 / `[W]` 弱引 3 项

---

## 4. 第 6 节草稿要点与**两个新发现**

`docs/paper/SECTION_06.md`（英文正文 + 中文口径核对表）：

### 4.1 数字全部经自动对账（22 项 + 敏感性网格）

```
OK  examined 231 / valuable 48 / not_a_failure 64 / not_executed 93
OK  unphysical 24 / unavoidable 2
OK  每族 20 / 12 / 7 / 6 / 3
OK  families 5 / slots 5 / signatures 11 / alt 14 / Shannon 2.1172 / Chao1 13.25
OK  rollout 137 / 134 / 48 / 48
OK  sensitivity baseline 48，网格 19×48 + 1×50
```

### 4.2 新发现 1：三档 2D 失败集合**严格嵌套**

之前只报了 `cautious 4/14、normal 7/14、aggressive 7/14`，但这个比较**不成立**——
三档的自适应加密点不同，各自采样集不可比（例：`(12.0, 5.25)` 只有 `cautious` 采了）。

改在**三档共享的 12 个格点**上比较：

| | 失败格数 | 失败集合 |
|---|---|---|
| `cautious` | **3** | {(10,4.5), (10,6.0), (14,4.5)} |
| `normal` | **5** | 上述 + {(12,6.0), (16,4.5)} |
| `aggressive` | **6** | 上述 + {(10,7.5)} |

**严格嵌套**：`F_cautious ⊂ F_normal ⊂ F_aggressive`，且无任何格点出现"更谨慎档失败、更激进档通过"。

### 4.3 新发现 2：两个格点不是挑出来的，是嵌套结构的**唯一见证点**

```
(16.0, 4.5) ∈ F_normal \ F_cautious      ← 唯一区分 cautious/normal 的格点
(10.0, 7.5) ∈ F_aggressive \ F_normal    ← 唯一区分 normal/aggressive 的格点
```

这正是 §6.5 做 N=5 的两个点。所以"防 cherry-picking"不该靠话术辩解，
而是由嵌套结构直接推出——**这一点比原计划的论证强得多**。

### 4.4 修正：敏感性表口径

原 `sensitivity_criterion_constants.json` 的 baseline 是 **60**（valid 过滤前口径），
与冻结的 48 不一致。已按冻结口径（正式目录 + `valid=True` + 去重）重算：

| `t_lag` \ `a_max` | 6.0 | 7.0 | **8.0** | 9.0 |
|---|---|---|---|---|
| 0.10 | 48 | 48 | 48 | **50** |
| 0.15–0.30 | 48 | 48 | 48 | 48 |

20 格中 19 格为 48，仅 `(0.10, 9.0)` 一格为 50。

---

## 5. 需要评审定夺的 5 处

1. **`examined` 分母口径**：报表只在 valuable 之间去重，`examined=231` 仍含 3 条重复的非 valuable 运行；全量去重为 **228**（valuable 不变）。
   - (a) 改 `report.py` 全量去重（分母 228，需更新冻结声明）；
   - (b) 维持 231 + 正文脚注（当前做法）。
2. **§6.2 的 40.3% not-executed** 是否要补一个"假设全部变成 collision"的翻转敏感性分析。
3. **§6.9 复现性坦白**放在 Results 还是挪到 Limitations（现放 6.9，因 6.3/6.5 的写法依赖它）。
4. **`actuation_limited` / `self_induced` 为空**：正文补一句"该分支由 3 条单元测试覆盖"，还是只在 Limitations 提。
5. **§6.4 改用嵌套结论后**，原"4/14 vs 7/14 vs 7/14"是否彻底不写进正文（我的建议：不写，只写共享格点结论 + 脚注说明采样差异）。

---

## 6. 备注

- 本轮 **0 次 CARLA 仿真**（仅出图与离线重算）。
- 新增文件：`docs/paper/SECTION_03.md`、`docs/paper/SECTION_06.md`、
  `figures/main_figure_profiles_en.png`、`results/sensitivity_criterion_constants.json`（重算）。
