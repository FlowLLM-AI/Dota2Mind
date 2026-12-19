# Linux 环境验证记录

[安装与重试](../scripts/linux/README.md) · [OpenHyperAI 兼容性排查与对照实验](openhyperai-compatibility.md) · [设计文档](design.md)

## 2026-12-20 · 第一次 Linux 验证（UTC+8）

目标是用真实 Dota 2 引擎运行 OpenHyperAI 5v5 自战。先检查环境和游戏资源，再确认双方脚本、比赛时钟和胜方。每个阶段独立记录证据。

| 项目 | 本次条件 |
| --- | --- |
| 主机 | Linux x86_64，内核 4.19，glibc 2.17。系统报告 128 个逻辑 CPU、754 GiB 内存。共享数据盘检查时约 3.05 TiB 可用。 |
| 运行环境 | Docker 26.1.4、Ubuntu 22.04、普通用户 UID。项目、游戏安装目录、Steam 登录状态分开。 |
| 工具版本 | SteamCMD 1797452023、Rust 1.100.1。Steam App ID 为 570，安装清单的目标构建号为 `27523821`。 |
| 代码 | [安装脚本 44d1086](https://github.com/FlowLLM-AI/Dota2Mind/commit/44d108640ce9cfe265d630bad7c7fea442b7a60e) · [通信探针 9afd140](https://github.com/FlowLLM-AI/Dota2Mind/commit/9afd140f1668a3dd43a8557e0ec3f7a89d1f028e) · [OpenHyperAI cb814c6](https://github.com/forest0xia/dota2bot-OpenHyperAI/tree/cb814c6c8dc51ed08045d6efd9f4a48147992711) |

### 1. 准备主机和代码

- 用 SSH 核对主机、CPU、内存、磁盘、目录权限和 Docker。数据目录由运行用户持有，权限为 `700`。主机缺少 SteamCMD 所需的 32 位加载器，改用容器内的运行库，保留宿主机系统库。
- 首次用 HTTPS 克隆项目，随后用 `git pull --ff-only` 更新。用 `git rev-parse HEAD` 核对开发机、GitHub 和 Linux 上的提交。移除试用的临时登录入口，统一使用仓库脚本。
- 首次运行使用预先构建的 Ubuntu 镜像，使用 Ubuntu 软件源镜像下载依赖。下载 SteamCMD 安装包并在容器里完成自更新。安装时 Docker 使用 3 个 CPU 和 6 GiB 内存上限，未分配 GPU。
- 导出固定提交的 OpenHyperAI `bots/`、`game/` 和许可证。用 Lua 5.1 检查 277 个脚本，`mode_roam_generic.lua:1070` 和 `FretBots/RoleDetermination.lua:144` 的 `goto` 报错。同一批文件用 Lua 5.2 检查全部通过。实际加载还要看引擎日志。

### 2. 复现安装问题

| 现象 | 现场证据与处理 |
| --- | --- |
| 匿名下载后提示成功 | SteamCMD 返回 `Success! App '570' fully installed.`。安装目录只有约 779 MiB，包含 Linux 可执行文件和着色器。文件检查发现缺少 `gameinfo.gi`、`pak01_dir.vpk` 和编号资源包。 |
| 无界面启动失败 | 直接运行 Linux 二进制，加载了 `libengine2.so`，随后报告 `Can't read 'dota/gameinfo.gi'` 并退出。此时没有开局。 |
| 直接运行脚本时提示占锁 | 旧 tmux 窗口正在等待输入账号，也持有文件锁。确认没有在下载后，退出旧提示，验证锁可以获取及释放。没有删除锁文件。 |
| 登录后开始下载 | 在 SSH 交互终端执行 `install`，完成 Steam Guard 验证。首次出现 `Cached credentials not found` 后仍可正常登录。观察到 `preallocating` 转为 `downloading`，01:21 进度从 3.72% 增至 5.42%。清单待写入量约 82.25 GB，网络下载量约 38.82 GB。 |
| 文件系统兼容提示 | 本机出现 `RESOLVE_BENEATH unsupported` 后仍有下载进度。判断成功要看最终退出状态、资源检查和实际启动。 |

### 3. 独立验证 Lua 到 Rust

从 Rust 发布清单核对 `rustc` 和 `rust-std` 两个安装包的 SHA-256，装入数据目录下的 `runtime/rust`。在无外网容器里执行 `bash scripts/linux/probe.sh`，限制 1 个 CPU 和 256 MiB 内存。LuaSocket 以 10 个模拟编号顺序请求本机 Rust 服务，每个编号 100 次。

| 测试 | 逐条回显一致 | P50 | P95 | P99 |
| --- | ---: | ---: | ---: | ---: |
| 提交前的脚本快照 | 1,000 / 1,000 | 0.088 ms | 0.119 ms | 0.134 ms |
| Linux 拉取 `9afd140` 后重测 | 1,000 / 1,000 | 0.087 ms | 0.117 ms | 0.131 ms |
| 安装期间按文档复测 | 1,000 / 1,000 | 0.089 ms | 0.136 ms | 0.173 ms |

以上耗时只包含串行传输与回显。游戏中的 `CreateHTTPRequest`、十名英雄并发、Rust 策略计算、下一帧执行和断连避险均需独立验证。

### 4. 安装完成与真实开局

- 01:36:04，SteamCMD 完成主游戏写入，构建号 `27523821`，挂载 8 个资源库。随即进入创意工坊更新，进度重新从低百分比开始。此时主游戏的 `StateFlags` 已经是 4，安装进程仍在运行。
- 01:38:35，创意工坊更新以 `No Error` 结束。安装锁释放后复检通过，清单中的主游戏大小为 83,064,961,950 字节，安装目录共约 80 GiB。核对了 `gameinfo.gi`、`pak01_dir.vpk`、分卷、`maps/dota.vpk` 和 Linux 可执行文件。
- 无界面测试使用独立 Docker 容器，禁用外网，只读挂载游戏文件。每个实例使用自己的脚本副本、日志和回环服务，未挂载登录目录。原速实例记录了双方加载 `hero_selection.lua`、10 次选人，并进入 `DOTA_GAMERULES_STATE_GAME_IN_PROGRESS`。
- 另一个阵容触发 [敌法师脚本第 491 行](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_antimage.lua#L490-L494) 的运行时错误。技能对象 `CounterSpellAlly` 为 `nil`。后续需单独验证技能是否存在及何时可用，不能把语法通过当成英雄兼容性通过。

### 5. 游戏内 Lua 到 Rust 回显

复现步骤见[真实游戏回包检查](../scripts/linux/README.md)。在独立副本中包装 `AbilityUsageThink()`，先执行原有回调，再采样位置并用 `CreateHTTPRequest(":4101")` 发送短 JSON。Rust 原样返回请求体。Lua 在回调里按原文核对，并用 `RealTime()` 记录从发起到收到响应的耗时。没有在游戏中替换策略或提交额外动作。

OpenHyperAI 默认为非调试模式，[改写的 print](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L72-L86) 会过滤输出。首次运行缺少回包证据，另一次临时副本的探针文件名不符合回调入口要求，均未计入下表。修正文件名后，仅在打印探针记录时临时打开调试输出。

有效样本为一次 135 秒限时测试，单容器 4 个 CPU、6 GiB 内存，设置 `host_timescale 4`，每名英雄约每 10 个游戏秒采样一次。正式比赛阶段，双方各 5 名英雄都有位置变化和匹配回包。分位数采用最近秩法。

| 统计范围 | 采样 / 匹配回包 | P50 | P95 | P99 |
| --- | ---: | ---: | ---: | ---: |
| 全窗口（含赛前） | 328 / 328 | 12.543 ms | 50.653 ms | 76.990 ms |
| 进入比赛后（游戏时间 4.50 至 305.83 秒） | 308 / 308 | 12.680 ms | 48.615 ms | 76.027 ms |

该实例没有记录到 Lua 运行时异常，但出现 34,879 条 `NumQueuedActions` 警告。[后续对照](openhyperai-compatibility.md)确认测试入口改变了物品回调使用的英雄。这批回显仅用于确认通信可达，不用于评估原版机器人行为。测试到时由 `timeout` 结束，退出码 124，无胜负。回显没有包含 Rust 推演耗时，不能据此确认决策的 150 ms 预算，也不能推断长期丢包率。

### 6. 后续验收

| 阶段 | 通过条件 | 结果 |
| --- | --- | --- |
| 完整安装 | SteamCMD 正常结束，资源检查通过，记录已安装的构建号 | 通过，构建 `27523821` |
| 真实开局 | 无界面启动，双方各 5 名英雄加载指定机器人，游戏时间推进 | 已验证，存在脚本兼容问题 |
| 连打两局 | 每局独立记录脚本版本、阵营、时长和胜方，第二局自动换边重开 | 待验证 |
| 游戏内通信 | 按英雄核对请求与响应，注入迟到和断连，核对动作回执 | 低频回显已通过，故障注入和动作回执待测 |
| 加速与并发 | 先单局原速，再分别测倍速和并行。报告完赛数、资源用量和过期比例 | 原速及 4 倍速配置均已开局，实际加速比与并行吞吐待测 |
| 稳定性 | 记录 100 局的完成、崩溃、超时、无结果及失败原因 | 待验证 |

每次补充记录时，保留代码提交、游戏构建、运行参数、观察结果和失败原因。原始日志留在私有数据目录。公开文档只保留脱敏后的复现步骤和结果。
