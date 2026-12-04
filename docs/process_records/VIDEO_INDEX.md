# 最终机动车测试场景视频

**在线模型生成的停走循环**：[短促前移后停车](../../outputs/queue_cycles_llm_v1/campaign/videos/branch_01/branch_01.mp4)、[较长跟进后停车](../../outputs/queue_cycles_llm_v1/campaign/videos/branch_02/branch_02.mp4)、[停下后再起步](../../outputs/queue_cycles_llm_v1/reused_campaign/videos/branch_01/branch_01.mp4)。每段约 20.5–20.6 秒，从约 8.5 秒开始观察后续。第三段复用同一次模型已保存的提案，单独执行，没有新模型请求。见[逐轮指标](QUEUE_CYCLES.md)。

**排队恢复对照**：[只有远端前车缓行，中间车不动](../../outputs/queue_recovery_v1/controls/videos/branch_01/branch_01.mp4)（18.6 s）；[中间车也跟进，自车随后起步](../../outputs/queue_recovery_v1/controls/videos/branch_02/branch_02.mp4)（18.7 s）。两段从约 8.5 秒开始比较，固定 BehaviorAgent；见[量化结果](QUEUE_RECOVERY.md)。

**停车节点后的两个后续（2026-11-20）：** [继续排队](../../outputs/online_branch_llm_v1/videos/branch_01/branch_01.mp4) 与 [前车起步、侧车跟进](../../outputs/online_branch_llm_v1/videos/branch_02/branch_02.mp4)。两段均为实际 CARLA 录像，18.6 秒，960×540，10 fps；从约 8.55 秒开始比较。可对照[独立重放结果与误差](ONLINE_BRANCH_SEARCH.md)。

最新核验视频：[增加背景车避碰与触发诊断后的真实 LLM 第二例](../../outputs/multi_vehicle_diagnostics_video/case_000002/case_000002.mp4)。录像与 3 次重复运行均有效，全车碰撞监测未记录到碰撞。下列旧视频只监测自车，其中 `multi_vehicle_llm_v2_video_retry/case_000003` 存在背景车互撞，不能称全场无碰撞；详见 [核查记录](NPC_COLLISION_AND_REACHABILITY.md)。

2026-11-20 历史 LLM 闭环：[第二批生成的前车制动＋侧车切入](../../outputs/multi_vehicle_llm_v2_video_retry/case_000003/case_000003.mp4)。旧版本只报告了自车无碰撞，后续核查发现背景车互撞。场景由 DeepSeek 读取第一批反馈后构造，详见 [MULTI_VEHICLE_LLM_LOOP.md](MULTI_VEHICLE_LLM_LOOP.md)。

2026-11-20 新增双背景车交互视频：[前车制动后侧车切入](../../outputs/multi_vehicle_video_v1/case_000004/case_000004.mp4)。两个事件均完成，本次无碰撞；同案例另有 3 次有效重复运行。详细证据见 [MULTI_VEHICLE_V1.md](MULTI_VEHICLE_V1.md)。以下为 2026-11-13 的单背景车历史视频。

录制日期：2026-11-13。视频来自 `outputs/motor_vehicle_llm_final/suite.json` 中的最终案例，在独立 CARLA 1.0 会话中重新执行。相机安装在 ego 后上方，画面左上角显示案例编号、场景族和仿真时间；检测到碰撞时右上角显示 `COLLISION`。

## 快速浏览

- 九案例精华集锦：`outputs/motor_vehicle_videos_all/motor_vehicle_highlights.mp4`，27.9 秒，960×540，10 fps。
- 九宫格总览：`outputs/motor_vehicle_videos_all/overview_contact_sheet.png`。
- 完整清单：`outputs/motor_vehicle_videos_all/recording_manifest.json`。

|案例|场景族|完整视频|本次录制结果|
|---|---|---|---|
|case_000001|前车制动|`case_000001/case_000001.mp4`|无碰撞|
|case_000002|静止车辆|`case_000002/case_000002.mp4`|无碰撞|
|case_000003|邻车加塞|`case_000003/case_000003.mp4`|无碰撞|
|case_000004|前车制动|`case_000004/case_000004.mp4`|无碰撞|
|case_000005|静止车辆|`case_000005/case_000005.mp4`|无碰撞|
|case_000006|邻车加塞|`case_000006/case_000006.mp4`|**车辆碰撞**|
|case_000007|邻车加塞|`case_000007/case_000007.mp4`|无碰撞|
|case_000008|前车制动|`case_000008/case_000008.mp4`|无碰撞|
|case_000009|静止车辆|`case_000009/case_000009.mp4`|无碰撞|

`case_000006` 在此前 5 次独立重复中均发生车辆碰撞；本视频用于直接查看该次碰撞过程。其他视频未碰撞只表示本次运行没有观察到失败，不等于策略在这些场景中安全。

## 重新录制

```powershell
# 全部案例
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py record --suite outputs\motor_vehicle_llm_final\suite.json --cases all

# 指定代表性案例
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' campaign.py record --suite outputs\motor_vehicle_llm_final\suite.json --cases case_000001,case_000002,case_000006
```

录制需要可渲染的离屏 CARLA 服务；运行结束后会销毁相机、车辆和事件传感器并恢复信号灯与天气。
