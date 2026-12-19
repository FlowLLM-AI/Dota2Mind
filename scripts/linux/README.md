# Linux 运行环境

[本次验证记录与已知问题](../../docs/linux-validation.md) · [设计文档](../../docs/design.md)

用普通用户在 x86_64 Linux 上运行。需要 Bash、Docker、curl、tar 和 flock。脚本优先使用当前用户的 Docker 权限，也支持免密 `sudo docker`。容器内以当前 UID 运行 SteamCMD。游戏资源、登录缓存与 Git 仓库分开。

## 1. 获取项目，确认数据盘

首次在代码所在的父目录执行前两行。已有仓库就进入项目根目录，从 `git pull` 开始。代码通过 Git 更新，游戏通过 SteamCMD 更新。

```bash
git clone https://github.com/FlowLLM-AI/Dota2Mind.git
cd Dota2Mind
git pull --ff-only
git rev-parse HEAD
uname -sm
docker version || sudo -n docker version

# 示例路径。复用已有安装时，每个新终端都要指向原来的数据目录。
export DOTA2_HOME="/mnt3/$USER/dota2"
df -h /mnt3
```

先确认有权限使用所选目录，磁盘能容纳游戏、安装暂存文件、日志和实验数据。已有数据根目录须归自己所有且权限为 `700`。不设置变量时脚本默认使用 `$HOME/.local/share/dota2mind`。

## 2. 准备镜像和安装游戏

直接在交互式 SSH 终端执行。首次准备运行环境，此后更新游戏只需执行 `install` 和 `check`。

```bash
bash scripts/linux/dota.sh prepare
bash scripts/linux/dota.sh install
bash scripts/linux/dota.sh check
```

- `prepare` 构建 Ubuntu 22.04 镜像，下载并初始化 SteamCMD。需要换源时可设置 `APT_MIRROR`，例如 `http://mirrors.aliyun.com/ubuntu`。
- `install` 输入已添加 Dota 2 的 Steam 登录名，随后在 SteamCMD 里输入密码、完成 Steam Guard 验证。看到 `downloading` 后让当前终端保持连接，直到验证和文件检查结束。已有 tmux 窗口可直接使用，无须再开一份安装会话。
- `check` 不登录，检查 Linux 可执行文件、游戏配置和资源包。只有可执行文件时仍会失败。通过后还要实际开局验证地图、机器人及结算。

`$DOTA2_HOME/login` 包含私人登录状态，不提交、不共享、不挂载给对局容器。`$DOTA2_HOME/game` 是 Steam 安装根目录。切换账号或更换服务器时应单独管理登录状态。

## 3. 遇到问题从哪里恢复

| 现象 | 处理 |
| --- | --- |
| `Cached credentials not found` | 第一次登录可能出现。继续按提示验证，输入有误时等进程退出再重跑 `install`。 |
| `Another SteamCMD operation is running` | 用下方命令检查锁。正在下载或校验就等它完成。旧终端若只在等待账号输入，回原窗口退出提示。保留锁文件，退出进程后锁会释放。 |
| 网络中断或 SSH 断线 | 先确认安装器是否仍在运行。退出后，使用同一个数据目录重跑 `install`，让 SteamCMD 验证已有文件。 |
| SteamCMD 显示成功，`check` 仍报缺文件 | 先核对 `DOTA2_HOME`。若曾匿名安装，切换到有游戏权限的账号重新执行 `install`。缺失 `gameinfo.gi` 时引擎会在开局前退出。 |

```bash
echo "$DOTA2_HOME"
du -sh "$DOTA2_HOME/game"
flock -n "$DOTA2_HOME/steam-install.lock" echo 'lock free' || echo 'busy or inaccessible'
tmux ls  # 仅当使用了 tmux 时需要
```

## 4. 核对 OpenHyperAI 脚本

用固定提交导出脚本。下面的命令只写入一个新的快照目录，已有相同目录时直接使用已有副本。若已在开发机克隆，可从那里导出相同的 Git 归档再传到服务器。

```bash
(
  set -euo pipefail
  ref=cb814c6c8dc51ed08045d6efd9f4a48147992711
  src="$DOTA2_HOME/src"
  mkdir -p "$src"
  if [[ ! -d "$src/oha-cb814c6" ]]; then
    git clone https://github.com/forest0xia/dota2bot-OpenHyperAI.git "$src/upstream"
    stage=$(mktemp -d "$src/stage.XXXXXXXX")
    git -C "$src/upstream" archive "$ref" bots game LICENSE | tar -xf - -C "$stage"
    mv -T "$stage" "$src/oha-cb814c6"
  fi
  runner=(docker)
  if ! docker info >/dev/null 2>&1; then runner=(sudo -n docker); fi
  "${runner[@]}" run --pull=never --rm --network none --cap-drop ALL \
    -v "$src/oha-cb814c6:/oha:ro" -w /oha "dota2mind-local:jammy-$(id -u)" \
    bash -eo pipefail -c 'find bots game -name "*.lua" -print0 | xargs -0 -n1 luac5.2 -p'
)
```

这只检查脚本语法。判断机器人是否实际运行，需要游戏日志中出现双方各 5 个不同英雄的脚本执行证据。

## 5. 单独检查 Lua 与 Rust 的本机通信

准备好镜像和可用的 Rust 编译器（1.65 以上）后，执行 `bash scripts/linux/probe.sh`。可用 `RUSTC` 指定编译器。脚本在无外网容器里启动一个只监听回环地址的 Rust 服务。LuaSocket 轮流用 10 个模拟机器人编号发送 100 轮请求，逐条比较响应，输出往返耗时。

该测试不需要 Steam 登录。它只覆盖串行 HTTP 传输。游戏里的异步回调、并发、动作执行和超时降级需要另外在对局中测量。

## 6. 在真实游戏中验证回包

完成安装并准备好 OpenHyperAI 快照和 Rust 编译器后，保持同一个 `DOTA2_HOME`，在项目根目录任选一种方式启动。回归测试使用[固定阵容](../../docs/openhyperai-compatibility.md)，便于复查敌法师和 Kez。

```bash
bash scripts/linux/smoke.sh --regression  # 指定 10 个玩家位的英雄
bash scripts/linux/smoke.sh               # 由 OpenHyperAI 选人
bash scripts/linux/smoke.sh --regression --timescale 16  # 手动指定倍速
```

两种模式都用 [stage.lua](probe/stage.lua) 修改本局副本，保留原始回调入口，保护空技能槽、检查目标视野并减少重复吃树。快照中找不到预期代码、匹配次数不符或改后 Lua 语法错误都会中止启动。原始快照和游戏资源保持不变。

容器禁用外网，Rust 只监听容器内的回环地址。Lua 在原技能回调后约每 10 个游戏秒发送阵营、玩家编号和序号，逐条核对返回内容。采样不会下达额外动作。游戏进程限时 135 秒，到时退出码为 124。用外层脚本的退出码判断验收结果，0 表示通过。

默认请求 32 倍速。`--timescale` 接受正整数，设为 1 可按原速运行。以输出的 `Observed speed` 为准，计算方式为开局后首尾采样的 `DotaTime()` 差除以 `RealTime()` 差。选人和加载单独耗时，完整运行的平均速度还会受它们影响。参见[倍速实测](../../docs/linux-validation.md)。

[验收脚本](probe/verify.awk) 要求正式开局后双方各 5 个玩家都有匹配回包。漏回、重复、错配、固定阵容不符，或全窗口出现脚本异常、跨单位调用、读取不可见目标等警告均判失败。赛前发出、开局后才收到的回包不计入正式样本。限时截断的未完成请求也会导致失败，需看日志判断原因。通过不代表完赛或策略有效。

每次运行打印独立的 `run=...` 目录，内含 `lineup`、`timescale`、`stdout.log`、`echo.log` 和 `exit-code`。验收时保存 `summary.txt`，包含实际速度、回包和各类引擎拒单计数。拒单用于诊断动作，单独出现不影响通信验收。可单独测试验收逻辑或复查新版日志。

```bash
bash scripts/linux/probe/test-verify.sh  # 离线，不需要 Steam 或 Docker
(cd scripts/linux/probe && lua5.2 test-tango.lua)  # 需要 Lua 5.2
# 将 run 设为脚本打印的目录后执行
awk -v lineup="$(cat "$run/lineup")" -f scripts/linux/probe/verify.awk "$run/stdout.log"
```

[设计文档](../../docs/design.md) · [SteamCMD](https://developer.valvesoftware.com/wiki/SteamCMD) · [Dota 2 Linux 容器参考](https://github.com/Passerby/dota2-env/blob/ef92a74357bf88fe88128cdb0186f9f5291da172/docs/DOCKER.md)
