# 本机真实联调记录（2026-11-12）

## 已配置

- DeepSeek：依据官方 API 文档使用 `https://api.deepseek.com` 和 `deepseek-flash`。用户提供的密钥仅保存在 Git 忽略的 `.env`，本文不记录。
- CARLA：安装包 `C:\SoftWare\Carla-1.0`；离屏运行在独立 RPC 端口 **2100**，地图 Town10HD_Opt。未构建 UE 或修改源项目。
- 配套 Python API：安装包 wheel 中的 pyd 提取到本工程 `vendor/carla_1_0/`，通过 `CARLA_PYTHON_API_DIR` 加载，不修改 conda 环境。即使配套 wheel 也报告 client `1.0` / server `1.0-6c726a4a3` 的版本字符串警告，尚未消除；已实测的命令和数据读取可用，不据此保证完整兼容。
- Laya：参考 `C:\Project\PyCode\ChatCarla\test_laya.py`，使用英文单分支、本地离线加载，device=cuda。权重位于 `G:\AI\huggingface\hub\models--convaiinnovations--laya\snapshots\7b928d828b7b0e022f929d9bd2e44165aa270148`。不联网下载、不运行示例原脚本的批量 benchmark。

## 已验证

- `outputs/deepseek_toy_live_retry/`：真实四角色 DeepSeek API + toy，4 次调用，共 3056 tokens（提供商回传口径）。
- `outputs/laya_toy_verified/`：本地 Laya GPU 实际推理，成功返回 choice / probabilities。最初解析误将 answers 当根节点，已修复。
- `outputs/carla_batch_verified/`：CARLA 事实碰撞、取消前车制动安全、缩短反应时间安全，三次初始速度约 15 m/s、间距约 16 m，完整性检查通过。
- `outputs/deepseek_carla_laya_live/`：真实三方两轮联调，8 次 DeepSeek 调用、12857 tokens。发现构造角色忽略调度参数而重复原场景，因此这次只证明集成与重放，不作为参数演化成功证据。
- 构造器现将已选调度参数作为硬约束应用，并保留 LLM 原始输出及 compiler 审计消息，增加回归测试。修复后两轮运行存于 `outputs/deepseek_carla_laya_verified/`，结果见该目录 report.md / summary.csv / memory.json。

最终两轮：间距均为 16 m，响应延迟从 **1.2 s 演化为 1.0 s**；两轮事实场景均碰撞，两个对照均无碰撞，6 次执行均通过完整性检查。正常 8 次 DeepSeek 调用，提供商回传总量 **7418 tokens**；Laya 两次均选择 accept_llm。这只验证演化计划实际执行，尚未定位安全边界或证明 Laya 的收益。11 项测试通过，工程文本及产物密钥扫描通过。

结束时已检查：世界中车辆 0、碰撞传感器 0、同步模式恢复为 false。随后仅关闭本次启动的离屏 CARLA 实例，释放显存；下次运行前需要重新启动服务器。

## 修复的问题

1. 初始版本只从 spawn point 寻找长无路口直道，Town10HD_Opt 中找不到；改用道路采样与最接近直行方向的路口分支。
2. 前车 transform 没有随位置调整朝向，可能出现非预期减速；现在明确统一朝向。
3. 两车初始速度设置存在异步生效差异；改用同步批量命令初始化，记录实际油门、制动、挡位、朝向、速度。
4. 无制动对照长时间驶出目标路段，可能碰到静态物体；改用同轮一致的交互观察窗。
5. 初始速度或间距不符合容差时禁止支持机制结论。
6. 多角色间调度参数可能被构造角色忽略；引入编译器硬约束和审计记录。

## 使用

在本工程目录、具备宿主网络与本机 RPC 访问权限的 PowerShell 中：

```powershell
Start-Process -FilePath 'C:\SoftWare\Carla-1.0\CarlaUnreal.exe' -ArgumentList '-RenderOffScreen','-nosound','-quality-level=Low','-carla-rpc-port=2100','-carla-streaming-port=2101','-carla-secondary-port=2102','-unattended' -WorkingDirectory 'C:\SoftWare\Carla-1.0' -WindowStyle Hidden
# 等待服务器启动后检查连接；不要重复启动相同端口。
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --doctor --check-carla
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode llm --backend carla --rounds 2
# 可选 Laya：
& 'C:\SoftWare\MiniConda\envs\chat_carla\python.exe' run.py --mode llm --backend carla --scheduler laya --rounds 2
```

每轮正常 4 次 API 调用、3 次仿真。Laya 可能选择原地重放，因此启用它不保证参数每轮改变。不启用 Laya 时，调度完全由 LLM 完成。

Laya checkpoint 存在温度参数越界警告，库会钳制受影响温度。未做驾驶领域校准，输出概率不能作为安全概率；当前只做可选的研究调度，尚无证据说明它提高场景生成质量。

CARLA 中的主车仍是脚本延迟制动控制器，不是真实 ADS；“当前设置支持触发机制”不等于发现生产系统缺陷。实验基线、消融、多随机种子、独立失效分类与真实 ADS 接入仍待开发。

官方接口依据：https://api-docs.deepseek.com/ 。本工程 `.env` 不提交，日志不含 API key。

## 2026-11-13 固定策略批量场景

最新实现和结果见 [FIXED_POLICY_RUN.md](FIXED_POLICY_RUN.md)。固定策略批量测试使用项目内 CARLA 客户端和 ScenarioRunner v1.0；不再使用本节早先“修改自车反应时间”的双车原型作为固定策略实验。
