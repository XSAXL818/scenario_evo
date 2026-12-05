# GEMINI_REPLY_05 —— 对 ROUND_05 的拍板与排版修补（原文归档）

## 1. 主图排版：重排（0 仿真），改为「上 3 + 下 2」满铺布局

不要改成"左三图 / 右统计"（左边挤三张相图会太窄），也不要留现在这种右下角空一大块的格局，
直接改成**严格对齐的双行满铺（`GridSpec` 上排 3 等宽、下排 2 等宽，适配双栏论文通栏主图）**：

- **上排（满宽 3 列）**：`cautious` / `normal` / `aggressive` 三张 2D 相图；
- **下排（满宽 2 列）**：左下 = 碰撞率柱图 + Fisher 精确检验，右下 = 最小净距散点与均值±标准差。

顺手修掉 4 处视觉瑕疵（`scenario_evo/visualize.py` 中 `plot_profile_discrimination`）：

1. **消除右下角空白**：上 3 + 下 2 布局直接解决；
2. **`A` 标注压住了标题**：三张相图左上角的黑字 `A` 全部盖住了标题首字母
   （`cautious`、`normal`、`aggressive`），把 `A` 的文本偏移挪到空心圈**右下方**
   （如 `xytext=(8, -14)`）即可；
3. **碰撞率柱图缺图例 & Fisher 文本选对比较组**：补一个绿/蓝/红三档图例；
   黄色文本框建议写**相邻单调对比**——`A: normal 0/5 vs aggressive 5/5 (p=0.0079)` 与
   `B: cautious 0/5 vs normal 5/5 (p=0.0079)`，直接闭环 `cautious > normal > aggressive`
   （比两组都写 `cautious vs aggressive` 更有说服力）；
4. **最小净距图加视觉分层**：在 A、B 两组中间加一条浅灰竖直虚线，给 `y < 0` 区域加一层
   极浅红底纹标出碰撞区。（如果目标投英文期刊/会议，顺手加一个 `--lang en` 开关，
   之后一键出英文投稿图。）

## 2. `cut_in` 上界：拍板保留「超界告警」，不要静默钳制

静默钳制会篡改输入参数、破坏实验可追溯性；超界告警
（`CUT_IN_VALID_TRIGGER_MAX_S = 5.0`）既防误用又保透明，完全符合预期，不用改。

## 3. 论文骨架与写作顺序：按 7 节骨架推进，先交第 3 节 + 第 6 节草稿审阅

- 整体结构锁定 7 节骨架（1. Intro / 2. Related Work / 3. Value Criterion & 1D Rollout /
  4. Adaptive Search & Reporting / 5. Experimental Setup / 6. Results & Analysis /
  7. Discussion, Limitations & Conclusion）；
- **推进节奏**：不要一口气写完 7 节。下一轮让执行方先重排主图，然后**只起草第 3 节
  （判据定义 + Table 1 分级常数表）和第 6 节（全部冻结数字、主图、敏感性表、
  97.8% 回放验证、`cutout_reveal` 阴性结论、双格点 Fisher 检验）**，
  发我把逻辑和数字口径审透，再由这两节倒推写 Intro、Abstract 和 Limitations，
  返工成本最低。

> 顺带赞一句：ROUND 05 的数据收口非常漂亮（`cautious` 在 B 点 5 次净距极差仅 3 mm，
> A/B 两组零差异对照 `p = 1.00`、差异组全部 `p = 0.0079`，`rollout.py` 修完多车净距后
> 22 条数值更正且 48/48 结论零翻转）。主图重排完就可以正式开写第 3、6 节草稿了。
