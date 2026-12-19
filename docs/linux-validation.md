# Linux 环境验证记录

[安装与重试](../scripts/linux/README.md) · [设计文档](design.md)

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

### 4. 后续验收

| 阶段 | 通过条件 | 结果 |
| --- | --- | --- |
| 完整安装 | SteamCMD 正常结束，资源检查通过，记录已安装的构建号 | 下载中 |
| 真实开局 | 无界面启动，双方各 5 名英雄加载指定机器人，游戏时间推进 | 待验证 |
| 连打两局 | 每局独立记录脚本版本、阵营、时长和胜方，第二局自动换边重开 | 待验证 |
| 游戏内通信 | 按英雄核对请求与响应，注入迟到和断连，核对动作回执 | 待验证 |
| 加速与并发 | 先单局原速，再分别测倍速和并行。报告完赛数、资源用量和过期比例 | 待验证 |
| 稳定性 | 记录 100 局的完成、崩溃、超时、无结果及失败原因 | 待验证 |

每次补充记录时，保留代码提交、游戏构建、运行参数、观察结果和失败原因。原始日志留在私有数据目录。公开文档只保留脱敏后的复现步骤和结果。
