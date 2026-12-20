# 04 · 对战环境与仿真

[设计文档](design.md) · [Linux 运行步骤](../scripts/linux/README.md) · [安装与加速实测](linux-validation.md) · [逐局结果](full-matches.md) · [05 · 评测与复盘](05-evaluation.md) · [问题与修复](openhyperai-compatibility.md)

**Linux 真实对战的 P0 已通过。** 截至 2026-12-20，已用 OpenHyperAI 自动完成开局、判胜、换边重开和四路并发。原有换边实验使用 Rust 回显服务。独立的[旁观实验](shadow.md)还会实时估计伤害，保留 OpenHyperAI 的操作权。断连后能否继续决策、动作是否过期以及长期稳定性仍需单独验证。

## 实验范围

| 方式 | 要回答的问题 | 现状 |
| --- | --- | --- |
| 完整对战 | 能否在真实 Dota 2 引擎中打到结算并核对胜方？ | 已在 Linux 验证，双方使用同版 OpenHyperAI |
| 局部推演 | 给定同一快照，哪种出手顺序更可能先击杀目标？ | 属于 02 决策引擎设计，尚未在本轮接入 |
| 离线回放 | 两版脚本在哪个观测点选择了不同动作？ | 属于 05 评测与复盘设计。日志解析测试只检查采集器，不能计作对局 |

<a id="two-games"></a>

## P0 · 自动连打两局

完成[安装与快照准备](../scripts/linux/README.md)并设置 `DOTA2_HOME` 后，在项目根目录按需执行一条命令。若只想验证单局，使用第一条。

```bash
bash scripts/linux/smoke.sh --full --regression
python3 -I scripts/linux/series.py --aggressive
python3 -I scripts/linux/series.py --aggressive --parallel 4
```

第二条运行两局。第三条先运行同样的两局，验收通过后再同时启动四局，共六局。`--aggressive` 让两队在条件合适时提高抱团推塔的优先级。省略该参数可保留原推进逻辑。省略单局命令中的 `--full` 则只做 135 秒通信检查，不能用它判胜。

1. **隔离启动。** [启动脚本](../scripts/linux/smoke.sh)为每局建立独立目录和容器。共享只读游戏资源，分别准备脚本副本、配置、Rust 回显进程和日志。游戏只在容器内访问本机回环地址。结束时只回收本局进程。
2. **确认开局。** 要求引擎进入正式对战状态，比赛时钟推进，十个玩家位的引擎选人记录与 Lua 实际采样一致。记录游戏构建、策略脚本和选人脚本各自的哈希。
3. **确认胜负。** [采集器](../scripts/linux/probe/match.py)只读本局日志。必须进入赛后状态，按引擎结算行、建筑日志和遗迹摧毁事件核对胜方。缺失结算行时可用被毁遗迹反推。证据冲突、没有胜负证据、超时或崩溃时不计胜方。
4. **自动换边。** [批次脚本](../scripts/linux/series.py)等待首局结束，再把两组英雄整体交换阵营，组内顺序不变。逐位核实第二局十个位置，并要求构建号、策略哈希和倍速相同。本轮交换的是阵容，不能据此比较两个策略版本的胜率。

### 如何判断通过

单局看 `runs/full-*/result.json`，批次看 `runs/series-*/series.json`。原始日志保留在对应的 `stdout.log`。

| 字段 | 含义 |
| --- | --- |
| `completed`、`winner`、`winning_roster` | 是否有可核验的完整赛果、胜方阵营和胜方阵容 |
| `probe_ok`、`all_probes_ok` | 单局和整批脚本与回包检查是否通过。完整赛果可以和脚本异常同时出现 |
| `rejected`、`fallback_calls` | 引擎拒绝的指令和上游回退次数。回显成功不能证明动作生效 |
| `overlap_seconds`、`completed_per_hour` | 所有实例共同运行的时间，以及按整批耗时折算的每小时完赛数 |

## Linux 批量运行

本轮在 Linux x86_64 上运行，每个容器限制 4 个 CPU 和 6 GiB 内存。先原速验证开局，之后测试多档加速。完整对战请求 32 倍速，局内实际速度约 3.5–3.8 倍。安装、故障与加速曲线见 [Linux 验证记录](linux-validation.md)。

| 阶段 | 完赛 | 脚本与回包通过 | 每小时完赛数 |
| --- | ---: | ---: | ---: |
| 串行换边 | 2 / 2 | 2 / 2 | 3.80 |
| 同版本四路 | 4 / 4 | 2 / 4 | 13.14 |
| 修复花粉袋坐标后四路复测 | 4 / 4 | 4 / 4 | 12.75 |

另有两场诊断局，共 12 场自然结束。首批四路的两局异常和复测结果分别保留，修复版只重测了并发。每种配置只测一个批次，不能用这个结果承诺持续一小时的产能。详见[逐局胜方、耗时、内存与 P95](full-matches.md)。

## 仍待验证

- **通信与动作。** 注入响应迟到和断连，确认 Lua 丢弃过期指令并继续安全行动。接入 Rust 决策后再统计实际动作回执、过期比例和线程预算。四路复测仍有 932 条引擎拒单，需要结合动作目标继续排查。
- **稳定性。** 连跑 100 局，分别记录正常完赛、脚本异常、超时、崩溃与无结果。8 路和 16 路属于后续扩容实验，尚未实测。
- **平台。** 本轮选择 Linux 路线。macOS 目前作为开发与分析环境，未验证本机无界面完赛。若需要在 Mac 执行，先验证资源加载、机器人回调、HTTP 和结算，再决定是否需要有界面房间。

## 参考实现

- [dota2-env 的 macOS 启动代码](https://github.com/Passerby/dota2-env/blob/ef92a74357bf88fe88128cdb0186f9f5291da172/dota2_env/bridge/game.py#L231-L316)和 [Docker 实验](https://github.com/Passerby/dota2-env/blob/ef92a74357bf88fe88128cdb0186f9f5291da172/docs/DOCKER.md)。
- [dragonghy/dota2bot 的批量对战脚本](https://github.com/dragonghy/dota2bot/blob/6b889a903c254e62acf246c4be401114a67ff9b0/tools/batch_test/run_batch.sh)。
