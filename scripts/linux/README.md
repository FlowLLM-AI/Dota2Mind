# Linux 运行环境

[本次验证记录与已知问题](../../docs/experiments/linux-validation.md) · [设计文档](../../docs/design.md)

用普通用户在 x86_64 Linux 上运行。需要 Bash、Docker、curl、tar 和 flock。脚本优先使用当前用户的 Docker 权限，也支持免密 `sudo docker`。容器内以当前 UID 运行 SteamCMD。游戏资源、登录缓存与 Git 仓库分开。

## 按任务选命令

首次部署按第 1–6 节顺序走。已有环境先在项目根目录确认 `DOTA2_HOME`。下面每行是一个独立任务，同一节中的不同倍速和模式可以按需选用。

| 目的 | 入口 | 会开新局吗 |
| --- | --- | --- |
| 核对本机安装 | [安装检查](#installation)中的 `dota.sh check` | 不会。检查通过后还需进游戏验证回包 |
| 只检查脚本逻辑 | [离线测试](#offline) | 不会。无需登录 Steam |
| 确认 Lua 能收到 Rust 回包 | [短局](#smoke)中的 `smoke.sh --regression` | 会。只验证通信和脚本运行 |
| 观察两个英雄按计划施法 | [双人场景](#duo) | 会。使用隔离场景 |
| 采集胜负、换边、测并发 | [完整对局](#full) | 会。先跑一局，再选串行或并行批次 |
| 让 Rust 与 Lua 独立操作斧王 | [单英雄 5v5](#axe) | `--axe --full` 会开局。已有日志用 `axe_report.py` 离线复查 |
| 检查战斗预测 | [旁观模式](#shadow) | `--shadow --full` 会开局。已有日志用 `shadow_report.py` 离线重算 |
| 核对阵容或比较场景 | [评测与复盘](#evaluation) | `roster` 和 `adaptive --pair` 只读档案。`adaptive --run` 会启动新局 |

<a id="offline"></a>

### 离线测试

在仓库根目录运行。第一条检查 赛果和评测报告的处理逻辑，第二条检查启动日志的判断逻辑。两者都不验证当前游戏构建是否兼容。

```bash
python3 -B -m unittest discover -s scripts/linux -p 'test_*.py'
bash scripts/linux/probe/test-verify.sh
```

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

<a id="installation"></a>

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

<a id="smoke"></a>

## 6. 在真实游戏中验证回包

完成安装并准备好 OpenHyperAI 快照和 Rust 编译器后，保持同一个 `DOTA2_HOME`，在项目根目录任选一种方式启动。回归测试使用[固定阵容](../../docs/experiments/openhyperai-compatibility.md)，便于复查敌法师和 Kez。

```bash
bash scripts/linux/smoke.sh --regression  # 指定 10 个玩家位的英雄
bash scripts/linux/smoke.sh               # 由 OpenHyperAI 选人
bash scripts/linux/smoke.sh --regression --timescale 16  # 手动指定倍速
```

两种模式都用 [stage.lua](probe/stage.lua) 修改本局副本，保留原始回调入口，保护空技能槽、检查目标视野并减少重复吃树。快照中找不到预期代码、匹配次数不符或改后 Lua 语法错误都会中止启动。原始快照和游戏资源保持不变。

容器禁用外网，Rust 只监听容器内的回环地址。Lua 在原技能回调后约每 10 个游戏秒发送阵营、玩家编号和序号，逐条核对返回内容。采样不会下达额外动作。游戏进程限时 135 秒，到时退出码为 124。用外层脚本的退出码判断验收结果，0 表示通过。

默认请求 32 倍速。`--timescale` 接受正整数，设为 1 可按原速运行。以输出的 `Observed speed` 为准，计算方式为开局后首尾采样的 `DotaTime()` 差除以 `RealTime()` 差。选人和加载单独耗时，完整运行的平均速度还会受它们影响。参见[倍速实测](../../docs/experiments/linux-validation.md)。

[验收脚本](probe/verify.awk) 要求正式开局后双方各 5 个玩家都有匹配回包。漏回、重复、错配、固定阵容不符，或全窗口出现脚本异常、跨单位调用、读取不可见目标等警告均判失败。赛前发出、开局后才收到的回包不计入正式样本。限时截断的未完成请求也会导致失败，需看日志判断原因。通过不代表完赛或策略有效。

每次运行打印独立的 `run=...` 目录，内含 `lineup`、`timescale`、`stdout.log`、`echo.log` 和 `exit-code`。验收时保存 `summary.txt`，包含实际速度、回包和各类引擎拒单计数。拒单用于诊断动作，单独出现不影响通信验收。可单独测试验收逻辑或复查新版日志。

```bash
bash scripts/linux/probe/test-verify.sh  # 离线，不需要 Steam 或 Docker
(cd scripts/linux/probe && lua5.2 test-tango.lua)  # 需要 Lua 5.2
# 将 run 设为脚本打印的目录后执行
awk -v lineup="$(cat "$run/lineup")" -f scripts/linux/probe/verify.awk "$run/stdout.log"
```

### 斧王 API 对照

在相同环境运行 `bash scripts/linux/smoke.sh --api`。可用 `--timescale` 指定倍速。此模式限时 135 秒，不能与 `--full`、`--regression` 或 `--swapped` 混用。它使用固定阵容，2 号玩家改用斧王。采样本身不下达动作。见 [01 的实测与待验收项](../../docs/01-bot-api.md#checks)。

- `MIND_API` 依次记录玩家 ID、游戏秒、原函数结果、同名方法结果、J 层结果、队列长度、技能采样序号、物品回调计数、物品回调看到的上次技能采样序号、写入该状态的玩家 ID。
- 结果以逗号分隔，数字为玩家 ID，后缀 `i` 表示无敌。`-` 表示空表，`nil` 表示没有取得表，`null`、`hidden`、`dead` 分别表示失效、不可见、死亡。
- `MIND_AXE` 依次记录玩家 ID、游戏秒、吼的等级、半径、能否施放和剩余冷却秒数。没有观测到已学会的吼或可见敌人、原函数与同名方法在本次查询中不一致、回调序号未对齐，均无法通过该测试。J 层主动筛选的差异单独统计。

### 不加载 OpenHyperAI 的原生查询对照

完成第 2 节游戏安装后即可运行，需要宿主机 Python 3.6 以上。无需 OpenHyperAI 快照和 Rust。每条命令新开一场限时 135 秒的测试，不能与其他阵容、`--full` 或 `--aggressive` 组合。

```bash
bash scripts/linux/smoke.sh --native --timescale 32
bash scripts/linux/smoke.sh --native --timescale 4
# 将 run 设为启动时打印的目录，可以重复分析已有日志
python3 -I scripts/linux/probe/native_report.py "$run/stdout.log"
python3 -B scripts/linux/probe/test_native.py  # 离线测试统计逻辑
```

保留安装包原有的 `game` 脚本。只向空的 `bots` 目录放入[选人](probe/native/hero_selection.lua)和[采样](probe/native/ability_item_usage_generic.lua)两个文件。阵容与 `--api` 一致。占用 `BuybackUsageThink` 做只读采样会替代默认买活行为，勿用于胜率比较。此模式不启动 HTTP 回显。

每行 `MIND_NATIVE` 依次为阵营、玩家、英雄、序号、游戏秒、观察者 x 和 y、死后首次存活标记、1200、1599、1600、重复 1200 的结果。奇数序号从小到大查，偶数从大到小查，最后均重查 1200。结果保留原序，每项为 `玩家:接口距离:x:y` 或 `hidden`、`null`、`dead`，空表记为 `-`。1600 只测边界。

[报告](probe/native_report.py)核对开局、十人阵容、序号和数据格式。要求每人至少两次采样，两个查询方向都出现可比较的多个目标。脚本报错、越权、视野警告或查询失败导致验收失败。拒单、超距、排序和重复查询差异单独统计，详见 [01 原生实测](../../docs/01-bot-api.md#native-check)。`summary.txt` 中的计数均按查询统计，不能按敌方人数解读。

### 动作队列与斧王施法

```bash
bash scripts/linux/smoke.sh --actions --timescale 16
# 用启动时打印的 run 目录复核
python3 -I scripts/linux/probe/actions_report.py "$run/stdout.log"
python3 -B scripts/linux/probe/test_actions.py  # 离线测试
```

依赖与 `--native` 相同。这个模式会在本局副本中用 [actions.lua](probe/actions.lua) 作为 `bot_generic.lua`，只给 2 号斧王下令。禁止与其他阵容、`--full` 或 `--aggressive` 合用。完成标记出现后启动器终止自己的游戏进程，上限 135 秒。倍速过低可能来不及跑完。看外层退出码和 `summary.txt`，未完成的场景不能计为通过。

每行 `MIND_ACTION` 从左至右为场景、采样点、游戏秒、x、y、当前动作、队列、吼的前摇标记、英雄施法标记、吼的护甲效果、剩余冷却秒数、魔法值。队列按索引 0 到 `NumQueuedActions() - 1` 读取，空队列记作 `-`。`start/sent` 包围首次提交，`before/after` 包围干预，另记状态变化、约每 0.1 个游戏秒的位置和最终状态。

[验收脚本](probe/actions_report.py)检查 19 个场景的轨迹、前摇、效果与冷却，拒绝缺少记录、脚本异常、引擎拒单或结果与[当前基线](../../docs/01-bot-api.md#actions)不符的日志。报告中 `before/after` 是队列快照，`path` 是依次进入各目标点 110 范围的记录，`quiet` 表示观察期内未看到吼的护甲和冷却，`fired` 未验证命中敌人。版本升级后先复核原始日志，再决定是否更新预期。

### 实际跳刀、嘲讽与回调冲突

```bash
bash scripts/linux/smoke.sh --blink --timescale 16
# run 设为上方命令打印的运行目录
python3 -I scripts/linux/probe/blink_report.py "$run/stdout.log"
python3 -B scripts/linux/probe/test_blink.py  # 离线测试
```

依赖与 `--native` 相同。只用于无外网的独立测试局，不与其他阵容、`--full` 或 `--aggressive` 组合。在本局的 `gameinit.lua` 副本末尾追加[场景初始化](probe/blink_setup.lua)，开局一次性给斧王跳刀并放置双方英雄。原安装文件保持只读。技能、物品和游走模式通过[同一份英雄状态](probe/blink/blink_trial.lua)协调。测试不依赖 Steam 登录、OpenHyperAI 和 Rust，不能用来评估胜率。

每行 `MIND_B` 依次为计划编号、场景、回调来源、事件、游戏秒、斧王 x 和 y、狼人与斧王的当前距离（不可见或未找到记为 -1）、跳刀和吼的剩余冷却秒数、吼的前摇、自身护甲效果、狼人嘲讽、队列长度、附近列表是否包含狼人、吼的半径。

[报告](probe/blink_report.py)要求六个场景均符合[预期轨迹](../../docs/01-bot-api.md#blink)。`near_lag` 是落地后附近列表首次返回狼人的游戏秒差，`-` 表示没有跳，`missing` 表示未观测到。`hit` 表示同时观察到嘲讽和施法效果。`unsafe` 是故意绕过保护的对照，预期观察到旧吼命中、未撤离。缺场景、脚本异常、越权读取、引擎拒单或超时未完成都无法通过。启动器看到 `MIND_BLINK_END` 后终止本局进程，上限 135 秒。

### Rust 决策、乱序和断连

```bash
bash scripts/linux/smoke.sh --decision --timescale 16
# 把 run 设置为启动时打印的原始目录。验收也会读取同目录的 decision.log
python3 -I scripts/linux/probe/decision_report.py "$run/stdout.log"
python3 -B scripts/linux/probe/test_decision.py
(
  set -e
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 --test scripts/linux/probe/decision.rs -o "$tmp/tests"
  "$tmp/tests"
)
```

使用和 `--blink` 相同的游戏场景，另需宿主机 Rust 1.65 以上和 Python 3.6 以上。启动器优先使用 `RUSTC`，也会查找 `$DOTA2_HOME/runtime/rust/bin/rustc`。每场测试独占容器和回环地址，不依赖 OpenHyperAI。不能与其他阵容、`--full` 或 `--aggressive` 组合。

[Lua](probe/decision.lua)通过 `CreateHTTPRequest(":4101")` 向本局 [Rust 进程](probe/decision.rs)发送 HTTP POST。只接受本测试的紧凑 JSON 数组，字段顺序固定。对局标识取运行目录名，复核时需保留这个名字。

| 方向 | 数组字段，按传输顺序 |
| --- | --- |
| Lua → Rust | 版本 1、对局、阵营 2、英雄玩家 2、序号、计划号、目标玩家 6、距离整数、跳刀就绪、吼就绪、危险标记。后三项用 0 或 1。 |
| Rust → Lua | 相同的前七项、意图（`initiate`、`retreat` 或 `hold`）、有效期 150 ms。 |

故障只作用于本局测试服务。Rust 对序号 2、3、6 分别延迟 350、70、70 ms。收到 7 后退出，启动器等 0.4 秒重启一次。Lua 通过新观测 8 验证恢复。实际经过的时间以 Lua 发送和处理时的 `RealTime()` 为准。这个模式会故意让请求重叠。

`decision.log` 记录进程号、请求、响应和退出点。`stdout.log` 的 `MIND_D` 依次为计划号、场景、事件、序号、意图或标记、游戏秒、实时时钟秒数、处理时请求年龄（毫秒）、斧王 x 和 y、目标距离、跳刀与吼的冷却、前摇、护甲、目标嘲讽、队列长度。`summary.txt` 中的 `seq=age_ms` 按处理顺序展示。参见 [01 的场景与验收结果](../../docs/01-bot-api.md#decision)。

<a id="duo"></a>

### 斧王和祸乱之源执行同一计划

依赖与 `--decision` 相同。每次启动一个无外网的独立对局，默认请求 4×。只修改该局的脚本副本，不加载 OpenHyperAI。不要与其他阵容、`--full` 或 `--aggressive` 混用。

```bash
bash scripts/linux/smoke.sh --duo
bash scripts/linux/smoke.sh --duo --timescale 8
# run 取启动器打印的原始目录，保留目录名及其中两个日志
python3 -I scripts/linux/probe/duo_report.py "$run/stdout.log"
DUO_LOG="$run/stdout.log" python3 -B scripts/linux/probe/test_duo.py
```

[场景初始化](probe/duo_setup.lua)复用跳刀实验的斧王和狼人，另放置祸乱之源。在第 2、27、52 个游戏秒分别开始正常跟进、先手撤退和目标消失，每轮采样 6 个游戏秒。看到 `MIND_DUO_END` 即停止，含加载上限 135 秒。若改变倍速，可能改变取消信号与回包的先后。未能制造预期时序也算验收失败。

[Lua](probe/duo.lua)向 [Rust](probe/duo.rs) 发送紧凑数组 `[1,"对局名",2,玩家,序号,计划,6,"事件"]`。天辉祸乱之源编号 1，斧王编号 2，目标狼人编号 6。响应保留前七项，随后是指令和有效期 150 ms。每名玩家单独递增序号。计划编号为 1 到 3。跟进查询和计划状态查询允许同时在途，各按自己的请求配对。

- `duo.log` 记录 Rust 收到请求的顺序、事件、指令和注入延迟。启动失败或消息格式错误可先看此文件。
- `stdout.log` 的 `MIND_PAIR` 记录计划、玩家、游戏秒、真实秒、事件、序号、值、坐标、目标距离、嘲讽、技能冷却、前摇、跳刀冷却和队列长度。距离 −1 表示找不到可见目标。`MIND_DUO_DAMAGE` 来自服务器伤害事件。
- `summary.txt` 展示命中、跟进、撤退和拦截时刻。退出码为零才表示[三种场景](../../docs/02-architecture.md#duo)全部通过。脚本错误、越权读取、拒单、回包过期、缺少伤害证据或取消后误施法均无法通过。设置 `DUO_LOG` 的单测会在内存中篡改日志样本，验证错误能被发现。

<a id="dynamic"></a>

### 校验等级、天赋与装备的实际效果

与先手评分共用本机安装、数值快照、Rust 编译器和容器。在项目根目录导出 `DOTA2_HOME` 后，任选一档运行。默认请求 8×。每次启动独立测试局，服务端只在对局副本里设置等级、物品和站位。

```bash
bash scripts/linux/smoke.sh --dynamic --timescale 8
bash scripts/linux/smoke.sh --dynamic --timescale 16
```

每轮先由祸乱之源施放蚀脑，再由斧王吼叫。Bot Lua 通过回环 HTTP 发送施法前读数，收到本局、本角色和本轮的 Rust 回执才执行固定测试动作。超时 150 毫秒的回执无效。服务端单独记录命中、位移、开始冷却和嘲讽起止，不向 Rust 提供答案。

查看 `summary.txt` 的 `sap_range` 与 `effective_range`、`cooldown` 与 `effective_cd`，分别比较技能接口读数和修正后的预测。`walked` 是从重置位置到蚀脑进入冷却时的净位移。原始证据在 `stdout.log`，错误可查 `dynamic.log`。详见[动态元数据实测](../../docs/03-metadata.md#dynamic)。

将 `run` 指向输出的对局目录。以下命令用当前代码复核原日志，无需开新局。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/dynamic_report.py" "$tmp/trial" "$run"
  TACTICS_BIN="$tmp/trial" DYNAMIC_RUN="$run" python3 -B "$p/test_dynamic.py"
)
```

<a id="damage"></a>

### 伤害结算与斩杀线

使用与动态元数据实验相同的安装和快照。导出 `DOTA2_HOME` 后，在仓库根目录执行。每条命令各开一场隔离局，默认请求 8×。两局的唯一区别是第二局在最后一轮添加薄葬。前面的普通保命对照两局都有。

```bash
bash scripts/linux/smoke.sh --damage --timescale 8
bash scripts/linux/smoke.sh --damage --grave --timescale 8
```

前七轮由服务端注入指定类型和数值的伤害，后三轮由服务端让斧王实际使用一级淘汰之刃。机器人负责事前观测和请求预测。Rust 返回值不会改变测试动作。详见[伤害验证与限制](../../docs/experiments/damage.md)。

保留运行目录中的 `build-id`、`lineup`、`grave`、`numbers.tsv`、`stdout.log`、`damage.log` 和 `summary.txt`。报告的 `hits` 行依次为原始值、格挡分支、未格挡分支、魔法和纯粹伤害，末列是八次物理伤害中落入较低分支的次数。`fresh_pipe` 行记录原始值、两段穿盾伤害和剩余护盾。`grave` 区分结算值和实际扣血。`blade` 记录阈值、是否斩杀和命中瞬间剩余生命，`cd` 为稍后采样到的冷却。

将 `run` 设为一场测试的完整目录，用下面的命令重新编译并复核。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/damage_report.py" "$tmp/trial" "$run"
  TACTICS_BIN="$tmp/trial" DAMAGE_RUN="$run" python3 -B "$p/test_damage.py"
)
```

<a id="combo"></a>

### 两次施法与保护到期

在仓库根目录执行。保留 `crates/combat`、`scripts/linux` 和 `scripts/metadata` 的相对位置。计算库无外部依赖，启动器仍用 `rustc`。以下第一段只运行纯计算测试，无需游戏。

```bash
(
  set -e
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  "$compiler" --edition=2021 --test crates/combat/src/lib.rs -o "$tmp/unit"
  "$tmp/unit"
)
```

以下每条命令启动一场真实隔离局。`sap-first` 先蚀脑，`blade-first` 先斩杀，`expire` 先斩杀且薄葬在两击之间失效。换成 `--timescale 16` 可复测另一档。

```bash
bash scripts/linux/smoke.sh --combo sap-first --timescale 8
bash scripts/linux/smoke.sh --combo blade-first --timescale 8
bash scripts/linux/smoke.sh --combo expire --timescale 8
```

查看每局 `summary.txt` 的 JSON。`before_second` 和 `predicted_final` 分别为第二击前、命中后的预测生命区间。`impacts` 记录实际施法、扣血和保护，`later_hp` 记录稍后的生命。`latency_ms` 是整次请求往返。`post_death_rejection` 保留死亡后的已知拒单。实验范围和实测编号见[07](../../docs/07-combat-engine.md)。

保留完整运行目录。将 `run` 指向实际目录后，以下命令用当前源码复查和测试反例。

```bash
(
  set -e
  : "${run:?请设置运行目录}"
  p=scripts/linux/probe
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/combo_report.py" "$tmp/trial" "$run"
  TACTICS_BIN="$tmp/trial" COMBO_RUN="$run" python3 -B "$p/test_combo.py"
)
```

<a id="tactics"></a>

### 先手评分与回放

复用双英雄实验的安装环境，另需宿主机和容器内的 `sha256sum`。在项目根目录运行，默认请求 4× 倍速。每条命令启动一场隔离测试。当前估计值只在构建 `27523821` 上做过校准，构建不一致时启动器会提示重新校准。

**四种评分实验共用[元数据快照](../../docs/03-metadata.md#scoring)。** `--tactics`、`--compare`、`--motion`、`--adaptive` 首次运行时自动从本机游戏提取缺失的快照。请先导出安装时的 `DOTA2_HOME`。启动日志打印本次快照标识。需要检查冲突时，查看 `$DOTA2_HOME/metadata/<快照标识>/manifest.json`。校验失败时检查游戏构建、客户端版本和本地原始文件，查明差异后再更新校准数据。

**复盘请保留整个对局目录。** 新记录包括 `numbers.tsv` 和 `vscripts/bots/facts.lua`。下面所有独立回放命令都使用当前仓库重新编译的程序。它优先读取可执行文件同目录的 `numbers.tsv`，若缺失则从 `$DOTA2_HOME/metadata` 读取固定版本。在没有安装游戏的 Linux 主机上，可把当局的 `numbers.tsv` 复制到新编译的 `trial` 旁。不要执行来自日志目录的未知程序。

```bash
bash scripts/linux/smoke.sh --tactics
bash scripts/linux/smoke.sh --tactics --timescale 8
```

每场依次测试蚀脑可用、短冷却、长冷却。启动器自动比对 Lua 请求、Rust 决策、服务端伤害事件和撤退位置，再用相同的 Rust 评分函数回放。单独查看 `summary.txt` 即可看到[评分结果](../../docs/02-architecture.md#tactics)。`tactics.log` 中的 `score` 行在计划号、斧王请求序号、斧王时间、队友采样时间和队友冷却之后，依次记录以下字段。

| 字段 | 含义 |
| --- | --- |
| `v1`、剩余冷却、允许等待 | 所有时间为游戏毫秒。允许等待取 1 或 0 |
| 立即跳的四个数 | 预计蚀脑命中、预计控制结束、有效伤害、得分 |
| 等一次的四个数 | 含义相同，已经等过时用四个短横线占位 |
| 撤退得分、选择 | `blink` 立即跳，`hold` 等 1.2 个游戏秒后重算，`stop` 撤退 |

以下操作不启动新游戏。将 `run` 设为上面打印的 `--tactics` 目录，`old` 设为之前通过验收的 `--duo` 目录。保留原目录名及 `build-id`、`lineup`、`stdout.log` 和对应的 Rust 日志。使用当前项目编译的程序重算，历史目录只提供数据。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/tactics_report.py" "$tmp/trial" "$run"
  python3 -IB "$p/tactics_report.py" "$tmp/trial" "$old"
  TACTICS_BIN="$tmp/trial" TACTICS_RUN="$run" python3 -B "$p/test_tactics.py"
)
```

对 `--tactics` 日志逐次复核实时评分。对 `--duo` 旧日志只取第一轮正常跟进，改变队友冷却做离线比较。测试在内存中修改时间、得分、回执和位置，检查报告能否拒绝不一致的数据。原始文件不变。

<a id="compare"></a>

### 同一局面强制执行三种动作

在已完成安装的 Linux 主机上运行，环境与 `--tactics` 相同。每条命令并发启动三个隔离容器，各自上限 4 CPU、6 GiB。每局含五轮，按需选择一档。

```bash
python3 -IB scripts/linux/probe/compare.py run --timescale 4
python3 -IB scripts/linux/probe/compare.py run --timescale 8
```

启动器在三局里分别使用 `--compare now`、`--compare later`、`--compare retreat`。三局共用同一套 [场景](probe/compare_setup.lua)，服务器在每轮前归位、恢复生命和魔法并设置技能冷却。第 2、27、52、77、102 游戏秒开始采样，每轮观察 9 秒。先运行原评分，再替换斧王的入场选择。队友仍要确认控制才施法，等待期间失去目标会直接取消。

输出的每行是一组配对。前三个数为场景号、蚀脑剩余冷却毫秒、狼人尝试离开的相对秒数，随后是模型原建议和三种执行结果。每种结果依次为控制期间蚀脑伤害、全部蚀脑伤害、斧王承伤、嘲讽持续毫秒。末列为三组中最高的控制期伤害减去原建议对应组的控制期伤害。零也可能代表三组都没有命中，需同时看承伤列。参见[对照实验与局限](../../docs/02-architecture.md#compare)。

复核时将 `now`、`later`、`retreat` 设为该批次输出的三个目录。保留原目录名及其中的 `arm`、`build-id`、`timescale`、`tactics`、`vscripts/`、`stdout.log` 和 `tactics.log`。以下命令只执行当前项目重新编译的评分程序。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/compare.py" report "$tmp/trial" "$now" "$later" "$retreat"
  TACTICS_BIN="$tmp/trial" COMPARE_RUNS="$now:$later:$retreat" python3 -B "$p/test_compare.py"
)
```

`MIND_BASE` 记录三名英雄每轮的起始坐标、生命和魔法。`MIND_TRY`、`MIND_LOCK`、`MIND_AWAY` 分别记录尝试离开、控制开始或结束、实际移走。`MIND_HURT` 记录服务器伤害事件，末列是伤害发生当时的嘲讽标记。`MIND_CLOSE` 记录该轮事件总数。报告会拒绝缺组、初始状态不一致、评分无法回放、动作不符、缺少伤害事件或撤退未完成的批次。重复测试时保留完整批次，避免从不同局中挑选对自己有利的分支。

<a id="motion"></a>

### 移动目标的 V1 / V2 配对测试

在构建 `27523821` 的 Linux 主机项目根目录运行。依赖与 `--tactics` 相同。每条命令并发启动两个隔离实例，每局最多 4 CPU 和 6 GiB。每个版本执行六轮，结束后自动重算两套评分并核对配对条件。

```bash
python3 -IB scripts/linux/probe/motion.py run --timescale 4
python3 -IB scripts/linux/probe/motion.py run --timescale 8
# 对两版同时启用嘲讽结束后立即撤退
python3 -IB scripts/linux/probe/motion.py run --timescale 4 --exit-after-call
python3 -IB scripts/linux/probe/motion.py run --timescale 8 --exit-after-call
```

`--motion v1` 和 `--motion v2` 都运行同一份 Rust 程序。每次记录两种建议，仅执行指定版本。沿用双英雄测试的 `tactics.log` 和 `stdout.log`。每场的 `arm` 文件记录实际版本。默认在第 5.6 个游戏秒发出撤退指令，失去目标等情况可提前中止。启用 `--exit-after-call` 后，跳吼成功的斧王在首次确认目标不再受控时立即后撤，运行目录中会有 `exit-after-call` 标记。保留启动器输出的原始运行目录，按 V1、V2 的顺序传给报告。

- `MIND_SIGHT` 由祸乱之源记录计划、请求序号、可见观测跨度（游戏毫秒）、起始距离、当前距离和蚀脑范围。`MIND_LEVEL` 是服务器记录的各英雄起始等级，不作为决策输入。
- `motion` 行依次是计划、斧王序号、折算后的剩余冷却、观测年龄、能否等待、上述四个距离观测字段、立即跳的命中样本数与总分、等待的命中样本数与总分、V2 选择。已经等过时用两个短横线标记等待不可选。
- 每个版本的结果依次是执行动作、控制期伤害、总伤害、斧王承伤、控制期伤害减承伤、控制结束后斧王承伤。`hold` 表示等待后取消，`hold+blink` 表示重新评分后跳刀。单场通过只表示轨迹有效，两场配对通过才可比较。

以下命令只重放旧日志。`v1`、`v2` 为同批次的两个目录。可选环境变量 `CALIBRATION_RUNS` 按 [02 中三组对照表](../../docs/02-architecture.md#compare)的顺序，用冒号分隔四个“立即跳”目录，供单测复核标定数据。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/motion.py" report "$tmp/trial" "$v1" "$v2"
  TACTICS_BIN="$tmp/trial" MOTION_RUNS="$v1:$v2" python3 -B "$p/test_motion.py"
)
```

[评分依据与实测限制](../../docs/02-architecture.md#motion)

<a id="adaptive"></a>

### V2 与 V3 · 观察、反打和撤退

环境与移动目标测试相同。每条命令同时运行两个隔离实例，使用同一套脱离规则和同一份初始观测。每局七轮，每轮记录 11 个游戏秒。仅对照评分与重新观察策略。

```bash
python3 -IB scripts/linux/probe/motion.py --adaptive run --timescale 4
python3 -IB scripts/linux/probe/motion.py --adaptive run --timescale 8
```

单独运行可用 `bash scripts/linux/smoke.sh --adaptive v2` 或 `--adaptive v3`。两版都在嘲讽结束后撤离。每局先做单场校验，配对命令还会检查起点、等级、初始评分、倍速、二进制与脚本是否相同。启动器不向评分器发送走位标签、目标终点或未来指令。

- `tactics.log` 中的 `adaptive` 依次记录计划、请求序号、已观察游戏毫秒、三种走位各自的命中样本数、完整承伤估计、立即跳净分、剩余时间内最乐观的净分、建议。三个分数字段均除以 72 还原为生命值。V2 局的 V3 评分只供对照，未执行的观察不累计时间。
- `stdout.log` 的 `MIND_PATH` 是事后核对用的服务器坐标，记录计划、游戏时间、狼人和斧王各自的 x、y。`MIND_TURN` 为狼人收到反打命令的时刻。`watch` 表示继续观察，`extend` 表示到第一撤退点后继续走。
- 结果末三项为撤退指令后承伤、首次到达撤退点后承伤、未确认脱离标记。承伤子项互相重叠，不可累加。末项为 1 时只能报告本轮观察到的伤害，不能认定已经脱离。

将 `v2` 和 `v3` 设为同一批的两个原始目录。可选环境变量 `EXIT_RUNS` 为 [02 移动目标记录](../../docs/02-architecture.md#motion)中四个“嘲讽结束即撤”批次的八个目录，按表格从上到下、每行先 V1 后 V2，用冒号分隔。设置后还会复核撤退成本的 24 个样本。

```bash
(
  set -e
  p=scripts/linux/probe
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/motion.py" --adaptive report "$tmp/trial" "$v2" "$v3"
  TACTICS_BIN="$tmp/trial" ADAPTIVE_RUNS="$v2:$v3" python3 -B "$p/test_adaptive.py"
)
```

[决策规则、对照结果和限制](../../docs/02-architecture.md#adaptive)

<a id="team"></a>

### 十人同时上报与多核基准

完成安装后，在项目根目录运行。宿主机需要 Python 3.6 以上和 Rust 1.65 以上。无需 OpenHyperAI。每条 `--team` 命令独立开一局，选 5、10 或 20 Hz，默认请求 2× 游戏速度。不要与其他阵容、`--full` 或 `--aggressive` 混用。

```bash
bash scripts/linux/smoke.sh --team 5
bash scripts/linux/smoke.sh --team 10
bash scripts/linux/smoke.sh --team 20
# run 为某次启动时打印的原始目录
python3 -I scripts/linux/probe/team_report.py "$run/stdout.log"
python3 -B scripts/linux/probe/test_team.py
```

每名英雄从正式开局起采集 300 个真实秒，十人全部结束后停止本局，含加载的上限为 490 秒。手动选择更高倍速时可能提前完赛，样本不足会验收失败。只在测试副本中使用固定选人和买活回调，不发移动、攻击或买活指令。

[Lua](probe/team.lua) 用紧凑 JSON 数组发送版本、对局名、阵营、玩家、序号、实时时钟毫秒、存活标记、x、y。[Rust](probe/team.rs) 原样返回前五项，后面是队伍版本、快照时刻、最老参与观测时刻、成员位掩码、集合点玩家和坐标。掩码第 i 位表示玩家 i 是否参与计算。空集合的玩家编号为 −1。

保留目录名、`hz`、`team.log` 和 `stdout.log`。报告按 Rust 的 `apply` 顺序重算集合点，再与 Lua 的 `MIND_TS`、`MIND_TR` 配对。版本送达只表示脚本及时读到，不能证明英雄执行了建议。结果解释见 [02](../../docs/02-architecture.md#bridge)。

离线基准无需启动 Dota 2。它只比较同一批合成战斗样本的计算耗时和结果一致性。

```bash
(
  set -e
  tmp=$(mktemp -d)
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  for p in team duo rollout; do
    "$compiler" --edition=2021 --test "scripts/linux/probe/$p.rs" -o "$tmp/$p-test"
    "$tmp/$p-test"
  done
  "$compiler" --edition=2021 -O scripts/linux/probe/rollout.rs -o "$tmp/rollout"
  for i in 1 2 3; do "$tmp/rollout"; done
)
```

<a id="full"></a>

## 7. 自动完赛、换边和多实例测试

复用前面的安装目录。宿主机另需 Python 3.6 以上，只用标准库。以下命令按需选一条，每条都会新开对局。

```bash
bash scripts/linux/smoke.sh --full --regression    # 单独跑完一局
python3 -I scripts/linux/series.py                 # 先后打两局，第二局自动换边
python3 -I scripts/linux/series.py --parallel      # 串行两局，再同时开两局
python3 -I scripts/linux/series.py --aggressive --parallel 4  # 主动推塔，串行两局再同时开四局
```

都可加 `--timescale 16` 等参数。要从已启动的固定阵容首局继续，可加 `--first full-XXXXXXXX` 到 `series.py` 命令。传入的是 `runs/` 下的目录名。脚本会等待这一局退出，重新核验原始日志，再启动换边局。只选取本次实验的首局，长时间间隔会影响串行吞吐统计。

第一局天辉为 A 组，夜魇为 B 组。第二局整队交换阵营，组内玩家顺序保持一致。两组都用同一版 OpenHyperAI。两局串行完成、阵容互换且构建和策略脚本一致后，调度器才会启动并发阶段。并发数取正偶数，正向和反向各占一半。每局独占脚本副本、网络、Rust 回显服务和日志。单个容器上限为 4 个 CPU 和 6 GiB，四路合计上限 16 个 CPU 和 24 GiB。

### 主动推塔模式

`--aggressive` 同时应用于两队，只改变运行副本中的推进倾向。未设置时按原版推进逻辑运行。对当前全英雄选择模式，15 分钟后，至少 3 名队友存活（含自己）、存活人数不落后、自身血量至少 60%，并且满足以下任意条件时，机器人更倾向于沿团队选择的路线推进。

- 己方存活人数领先，或持有不朽之守护。
- 全队装备价值估计领先至少 8,000。
- 比赛时间已达到 30 分钟。

附近没有敌人时允许落单英雄向队伍靠拢。仍保留基地防守、局部人数、技能等待和防偷塔检查。每条 `MIND_RALLY` 表示该英雄过去约 10 个游戏秒内触发过推进加权，末列为 1 表示采样当时正处于推塔模式。采样不能证明已经攻击建筑。

### 如何看结果

- 每局输出到 `runs/full-*/`。先看 `result.json` 的 `completed`、`winner`、`winning_roster`、`game_seconds` 和 `problems`。胜方的 `radiant`、`dire` 分别表示天辉、夜魇。单局自动选人没有 A/B 分组。
- 启动脚本只管理自己的游戏进程。在日志出现 `POST_GAME` 后留出写日志的时间，再终止进程，故可能看到退出码 143。限时为 3600 秒，超时返回 124。判胜必须有正式开局、时钟推进、十名英雄的选人和实际运行记录、赛后状态及一致的胜负证据。超时、崩溃、证据冲突或缺失均不计胜方。
- `probe_ok` 单列脚本和通信健康状况。游戏可能自然结束，同时存在 Lua 异常。完整局命令的退出状态表示是否成功取得有效赛果，评测策略时还需检查 `probe_ok`、`summary.txt` 和拒单原因。原始日志保留在 `stdout.log`，开局前失败则查看启动终端或该局的调度日志。
- 每个批次输出到 `runs/series-*/`。串行完成后写入 `series.json`，并行结束后更新。核对 `serial` 和 `parallel` 的 `matches`、`all_probes_ok`、`wall_seconds`、`overlap_seconds` 和 `completed_per_hour`。吞吐按每阶段从首个引擎启动到最后一个退出的时间折算。所有并发实例的运行区间必须存在共同交集。用 `game_seconds_per_second` 比较每秒推进的总游戏时间，减少长短局对完赛数比较的影响。

在本地运行 `python3 -B scripts/linux/test_series.py` 即可验证胜负采集、阵容校验和并发前置检查，无需安装 Dota 2。要复测已生成的主动推进副本，设置 `run` 为对应的运行目录，执行 `lua5.2 scripts/linux/probe/test-stage.lua "$run/vscripts/bots"`。此测试直接加载本次生成的函数片段，请使用自己运行生成的副本。

<a id="axe"></a>

### 单英雄斧王实战

<a id="lane-test"></a>

**只跑对线前 15 分钟。** 用下面的命令先做回归检查，再串行启动两场真实 5v5。指定一局已完成且有风险推演记录的健康斧王历史局。`--pairs 1` 为原策略、候选策略各一局。`--pairs 2` 为原、候、候、原四局。每局最多使用 8 核。首次运行会打印 `batch=...`。

```bash
history_run="$DOTA2_HOME/runs/full-8inAl3Ix"
python3 -IB scripts/linux/axe_pipeline.py lane --history "$history_run" --pairs 1
```

[对线实验](../../docs/experiments/axe-pipeline.md#lane)固定开 `--growth --wave --guard`，服务器每 5 分钟采样，15 分钟采样后终止，仅保存 `lane-*/lane.json`。计分点后终止进程有短暂延迟，最后可能有未完成的请求。此模式没有胜负。候选只会尝试补原目标，两个模式都会记录补刀取消原因，均不改变默认完整局。

```bash
# batch 取上一步输出，复核原始日志和批次报告，不开局
python3 -IB scripts/linux/axe_pipeline.py audit "${batch:?请设置批次目录}"

# 也能单独分析一场或多场完整局的前 15 分钟，不要求原局有对线采样
python3 -IB scripts/linux/probe/axe_lane.py --history "$history_run"
```

要重复比较一次撤退路线改动，使用[斧王打磨流程](../../docs/experiments/axe-pipeline.md)。在仓库根目录指定 `history_run` 为一场已完成且复盘健康的斧王对局目录。以下命令在回归通过后**实际启动两场完整局**。

```bash
python3 -IB scripts/linux/axe_pipeline.py run --history "${history_run:?请设置历史局目录}" --pairs 1
```

如需单独诊断，可给 `--axe --full` 添加 `--route shadow` 记录路线建议，或 `--route live` 允许执行绕行。省略该选项仍使用原有回泉方向。此处的 `shadow` 仅指斧王的移动路线，与独立的 `--shadow` 旁观阵容分开。

按前文设置 `DOTA2_HOME`，准备好游戏、OpenHyperAI、Rust 编译器和 Python 3.10+。以下命令会启动一场本地 5v5。天辉玩家编号 2 的斧王交给 Dota2Mind，其余九人使用固定的 OpenHyperAI 副本。同一局不能再选 `--aggressive`、`--shadow`、`--regression` 或其他阵容。

```bash
bash scripts/linux/smoke.sh --axe --full --timescale 32
```

把 `--wave` 加到 `--axe --full` 命令可试验[就近收兵](../../docs/experiments/axe-multicore.md)。该开关只允许用于斧王完整局。默认使用第二轮策略，旧版、第二轮、兵线版和撤退保护版均能用同一个程序离线重放。

`--guard` 只用于斧王完整局。12 分钟后，斧王遇到危险时，即使敌人暂时消失也会继续后退最多 2.5 游戏秒。队友到场后会重新判断。可以和 `--growth`、`--wave` 组合。要单独评估撤退保护，保持其他参数不变，依次跑以下两场。

```bash
bash scripts/linux/smoke.sh --axe --full --growth --timescale 32
bash scripts/linux/smoke.sh --axe --full --growth --guard --timescale 32
```

两场分别采样，不能据此把输赢差异都归因于撤退保护。单独检查[同一批输入的动作变化](../../docs/experiments/axe-multicore.md#guard)时，使用下面的复盘命令。

默认 `--threads auto`。启动时 Rust 在宿主机和容器内分别调用 `available_parallelism()`，对可用逻辑 CPU 数取较小值，最多 8 个，含参与计算的主线程。探测失败时使用 1。可以显式传入 `--threads 1` 到 `--threads 8`，超过可用量会拒绝启动。手动设定只影响 Rust，Docker 按宿主机可用量分配最多 8 个 CPU 的时间配额，游戏、回显和 Rust 共享。限额按单局计算，多局同时运行时会叠加。

每局 `cpu-limit`、`threads-requested`、`threads` 分别记录容器配额、请求值和实际计算线程数。`axe.log` 保存每个请求的决定、风险计数和决策耗时。`axe.json` 里 `cpu.risk_us` 是 Rust 推演的微秒分位数，`wall_ms` 与 `game_ms` 分别是 Lua 从发出到读取回复的现实毫秒与游戏毫秒。

先保存启动时的 `run=...`。本局目录下的 `shop.json` 记录开局配方，`stdout.log` 中的 `AXE_STATUS` 记录约每 15 游戏秒一次的等级、生命、金钱、剩余技能点及六格装备。`result.json` 由胜负采集器生成，`axe.json` 在赛后由 Rust 重算，口径见[实战记录](../../docs/experiments/axe-multicore.md)。两份报告分开，复盘失败仍保留赛果。检查 `warnings`、`dropped`、`cancelled` 和 `spells_unconfirmed`。

**复查已有对局。** 在仓库根目录设置 `run` 为自己的运行目录，下面只编译当前源码并读取旧日志。第二次调用查询序号 1，换成日志中其他 `AXE_IN` 的序号即可。输出中的 `received` 为空时，`replay` 仅代表离线推算。`--save` 会写入 `axe.json`，不可和 `--seq` 同用。出现警告时报告命令以非零状态退出。

```bash
(
  set -e
  : "${run:?请先设置运行目录}"
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  tmp=$(mktemp -d)
  trap 'rm -f "$tmp/axe"; rmdir "$tmp"' EXIT
  "$compiler" --edition=2021 -O crates/axe/src/main.rs -o "$tmp/axe"
  python3 -IB scripts/linux/probe/axe_report.py "$tmp/axe" "$run"
  python3 -IB scripts/linux/probe/axe_report.py "$tmp/axe" "$run" --seq 1
)
```

**对照撤退保护。** 对版本 2、3、4 的日志，在上面的子 shell 内增加 `python3 -IB scripts/linux/probe/axe_report.py "$tmp/axe" "$run" --compare-guard`。该选项只输出对照结果，不写回比赛记录。已有告警仍会返回非零退出码。`live_guard` 标明原局是否开了保护，两种方向都按“关闭 → 开启”报告。`baseline` 是关闭时的动作数，`changed_to_back` 是变为撤退的动作数。`changed_with_live_sent` 仅统计原局有提交回执的变化。`isolated_deaths` 列出最后一次观测没有队友的阵亡及其前 10 秒内有变化的请求序号，时间锚点是最后一次观测。`first_visible_enemy_seq`、`first_retreat_sent_seq` 分别记录窗口内首次看见敌人的序号和首次实际提交后撤或回泉的序号。`resumed_orders` 是此后又提交的走线、集合、收兵或补刀指令。这些序号可用 `--seq` 复核，不能仅凭指令推断走位方向或损失的正补。

<a id="task-parity"></a>

**复核任务拆分。** 在项目根目录执行。`run` 选择已结算且有版本 2 及以上观测的斧王对局。`check` 校验 Lua、Python、Rust、离线三人开雾分工与历史决策，不启动游戏。`axe_parity.py` 可在最后追加其他对局目录，支持包括旧版在内的四种协议。只使用可信的源码和二进制。

```bash
(
  set -eo pipefail
  : "${run:?请先设置运行目录}"
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  python3 -IB scripts/linux/axe_pipeline.py check --history "$run"
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  git archive 49faa0c crates scripts/linux/probe/http.rs | tar -x -C "$tmp"
  "$compiler" --edition=2021 -O "$tmp/crates/axe/src/main.rs" -o "$tmp/before"
  "$compiler" --edition=2021 -O crates/axe/src/main.rs -o "$tmp/after"
  python3 -IB scripts/linux/probe/axe_parity.py "$tmp/before" "$tmp/after" "$run"
  python3 -IB scripts/linux/probe/axe_report.py "$tmp/after" "$run" --tasks
)
```

第一条复盘逐行比较旧版单线程、新版自动线程的动作和两项风险计数，再检查并行重放有没有打乱顺序。只排除耗时差异。后续有意修改策略时按实验目标分析差异，不应强求与 `49faa0c` 相同。

第二条复盘按装备栏首次采到跳刀时的请求序号切分，之后发出的请求归到 `blink_seen`。采样有间隔，`blink_unseen` 只表示还没采到。`blink_offers` 统计 Lua 提供的跳入机会，旧协议缺字段时为 `null`。`blink_outcomes` 按这批机会实际收到的动作及回执分组。`blink_samples` 列出请求序号、最近敌人距离、两种往返时间、回执和接吼状态，可配合 `--seq` 逐条追查。`submitted` 按动作统计发育与走线、撤退与回泉、吼与跳入、其他四类已提交指令。单次吼也可能用于反手，不能由此推断战术意图。`vetoes`、`missing_reply` 单列被拒动作和没有有效回执的请求。`chains` 是跳后接吼的后续状态，不额外加一次提交。此命令不覆盖 `axe.json`。

**比较多核速度。** 用新版已完赛的目录，运行时不会开局。基准从 1 线程测到本机自动上限，每档四轮，单独比较确实进行了推演的请求。它要求每个线程档位的动作和两项风险计数逐行一致。原版十二字段日志只能用上面的回放命令复核。

```bash
(
  set -e
  : "${run:?请先设置运行目录}"
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  tmp=$(mktemp -d)
  trap 'unlink "$tmp/axe"; rmdir "$tmp"' EXIT
  "$compiler" --edition=2021 -O crates/axe/src/main.rs -o "$tmp/axe"
  python3 -IB scripts/linux/probe/axe_bench.py "$tmp/axe" "$run"
)
```

**单独验证装备与斩杀。** 下列命令会启动隔离测试局，预设站位、技能、装备和目标生命。检查服务器观察到的实际嘲讽、刃甲反弹状态和淘汰之刃伤害。这个模式不接受 `--full`，不计入自然胜负。

```bash
bash scripts/linux/smoke.sh --axe-drill --timescale 8
```

**验证斧王的天赋和后期装备。** 默认不启用。先用隔离场景，服务器补金币并逐级提升等级，斧王留在泉水，自行加点、购买、合成和换格。报告检查购买顺序、四个天赋首次生效的等级、剩余技能点、吼的半径与六个主装备格。测试不计入胜负。

```bash
bash scripts/linux/smoke.sh --axe-drill --growth --timescale 16
```

在完整局中运行 `bash scripts/linux/smoke.sh --axe --full --growth --timescale 32`，金币、经验、信使和背包都按正常对局处理。`shop.json` 记录 `growth` 和按当前版本计算的 `late_cost`。检查 `axe.json` 的 `level_orders` 与 `trained`，前者记录加点请求，后者仅收录后续观察到等级提高的技能及当时剩余点数。`first_equipped` 是首次在主装备格采样到的时间。购买成功到实际佩戴之间可能还要等信使送货或安全换格。

**无需安装游戏的回归测试。** 在仓库根目录使用 Python、Lua 5.1 或 5.2 和 Rust 1.65+。

```bash
python3 -B scripts/metadata/test_axe_shop.py
python3 -B -m unittest discover -s scripts/linux -p 'test_axe*.py'
lua scripts/linux/probe/test-axe.lua
(
  set -e
  tmp=$(mktemp -d)
  trap 'rm -f "$tmp/test-axe"; rmdir "$tmp"' EXIT
  "${RUSTC:-rustc}" --edition=2021 --test crates/axe/src/main.rs -o "$tmp/test-axe"
  "$tmp/test-axe"
)
```

<a id="shadow"></a>

### 完整 5v5 战斗预测

```bash
bash scripts/linux/smoke.sh --shadow --full --timescale 32
```

每次启动一局，使用标准 OpenHyperAI 和固定阵容。天辉玩家编号 1、2 分别为祸乱之源、斧王，夜魇 ID 为 5–9。这里的编号是玩家 ID。`--shadow` 需要 `--full`，不能和 `--aggressive`、`--regression` 或 `--swapped` 合用。游戏数据、镜像和元数据要求同上。仅在运行副本里安装观察代码。

原来的回显服务仍监听容器内的 `127.0.0.1:4101`。独立的 Rust 服务在 `4102` 接收可见观测。游戏无需等待它返回。服务器侧的伤害和死亡事件只写入日志。`result.json` 保存完赛和胜方，`shadow.json` 保存预测复核，先分别检查 `probe_ok` 和 `warnings`。`teammate_only_warnings` 单列对非队友调用受限接口的次数。旁观报告失败时已取得的比赛结果仍然保留。具体口径和实测见[完整局复盘](../../docs/experiments/shadow.md)。

启动器在开局前把预警规则和 SHA-256 摘要写入 `holdout-plan.txt`。保留完整运行目录。把 `run` 设置为启动日志中 `run=` 后面的路径。下面的命令在项目根目录执行，用当前版本的 Rust 重新核对原局，标准输出为 JSON。可加 `--save` 更新对应目录里的 `shadow.json`。

```bash
(
  set -e
  : "${run:?请设置运行目录}"
  p=scripts/linux/probe
  compiler=${RUSTC:-rustc}
  if [[ -z ${RUSTC:-} && -x "$DOTA2_HOME/runtime/rust/bin/rustc" ]]; then compiler="$DOTA2_HOME/runtime/rust/bin/rustc"; fi
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  "$compiler" --edition=2021 -O "$p/duo.rs" -o "$tmp/trial"
  python3 -IB "$p/shadow_report.py" "$tmp/trial" "$run"
)
```

离线反例可运行 `python3 -B scripts/linux/test_shadow.py`。另用 `(cd scripts/linux/probe && lua test-shadow.lua)` 检查双英雄共享模块下的采样、敌方接口和不回包的情况，均无需安装游戏。`shadow_report.py` 会重新读取引擎日志和运行副本，检查比赛结果、服务器登记的十人阵容、快照和每条已收到的 Rust 回包。把服务器命中结果喂给预测器会破坏评测，因此重算只发送 `MIND_SH_IN` 行。

<a id="evaluation"></a>

## 8. 评测与复盘

在项目根目录执行，`DOTA2_HOME` 指向上述 Linux 安装目录。以下为已有记录的示例，替换成自己的批次和运行目录即可。前两个命令只读档案，不启动游戏。`roster` 需要 Python 和 awk。`adaptive` 还需 Rust 编译器，会使用当前源码编译回放程序。原局二进制只用于核对摘要。

```bash
r="${DOTA2_HOME:?请先设置安装目录}/runs"
out=$(mktemp -d "$DOTA2_HOME/eval-XXXXXXXX")
python3 -IB scripts/linux/evaluate.py roster \
  "$r/series-mfsrcho9" "$r/retest-ui9ge74w" > "$out/roster.json"

python3 -IB scripts/linux/evaluate.py adaptive \
  --pair "$r/smoke-B0LDOszb" "$r/smoke-IJ0xCmwl" \
  --pair "$r/smoke-xHPrrZtu" "$r/smoke-ybi99h7Q" > "$out/replay.json"
```

需要新样本时，以下命令实际启动四个隔离局。按参数顺序跑两对，每对同时启动 V2 和 V3，各跑七个场景。资源按同时运行两局预留。重复 `--run 4` 可以在同一请求倍速下增加重复次数。不要和 `--pair` 混用。

```bash
python3 -IB scripts/linux/evaluate.py adaptive --run 4 --run 8 \
  > "$out/fresh.json" 2> "$out/launch.log"
```

- 先看退出码和 `rejected`。证据缺失、配对异常时退出 1。启动或编译失败还需看标准错误，失败批次单独保留。退出 0 只表示证据通过校验，仍要检查脚本健康和收益。
- `roster` 的 `phases` 分别列出完赛数、脚本与通信通过数、阵容胜局和拒单。`adaptive` 的 `accepted[].cases` 给出首次输入、实际动作序列和伤害明细。`groups` 按构建、倍速、二进制、脚本及可用元数据的组合摘要分组，重新编译导致摘要变化也会单列。
- 两类报告都保留基线。详见[05 · 评测口径](../../docs/05-evaluation.md)和[06 · 去留规则](../../docs/06-evolution.md)。本地运行 `python3 -B scripts/linux/test_evaluate.py` 可检查反例，无须安装游戏。

[设计文档](../../docs/design.md) · [SteamCMD](https://developer.valvesoftware.com/wiki/SteamCMD) · [Dota 2 Linux 容器参考](https://github.com/Passerby/dota2-env/blob/ef92a74357bf88fe88128cdb0186f9f5291da172/docs/DOCKER.md)
