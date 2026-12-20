# Dota2Mind 设计索引

[项目首页](../README.md) · [实验记录](experiments/README.md) · [Linux 安装与复测](../scripts/linux/README.md)

**目标是让五名机器人在本地 Dota 2 房间里自主打完整局，并能解释每次关键选择。** 先用斧王和祸乱之源把一件事做清楚。斧王现在跳过去吼，队友能否及时跟上？如果目标转身、进入迷雾或队友来不了，谁负责叫停？

现阶段迭代固定版本的 Lua 与 Rust 脚本。真实 5v5 可以使用十名 OpenHyperAI 机器人作基线，也可以用[单英雄模式](experiments/axe.md)让 Rust 和 Lua 接管天辉斧王。强化学习单独研究，当前开发与验收不依赖训练环境、模型权重或云端推理。

## 先看哪一篇

| 专题 | 负责回答 | 已有证据与边界 |
| --- | --- | --- |
| [01 · Bot Scripting API](01-bot-api.md) | [原生接口](01-bot-api.md#native)、[上游封装](01-bot-api.md#oha)、[执行入口](01-bot-api.md#adapter)分别能做什么？ | 已验证跳吼、取消和断连处理。通用适配器待实现 |
| [02 · 框架、多核与决策](02-architecture.md) | 谁维护状态、分配计算、发布计划？ | 已测十人上报、双人执行和离线多核。五人实战控制待验证 |
| [03 · 元数据与更新](03-metadata.md) | 怎样锁定游戏数值、发现漂移和回退？ | 已有官方源检查、Issue 和本地快照。监测字段有限 |
| [04 · 对战与仿真](04-simulation.md) | 怎样启动、隔离、判胜、换边和并行运行？ | Linux 已实测四路。百局稳定性和 Mac 主机运行待验证 |
| [05 · 评测与复盘](05-evaluation.md) | 怎样区分动作失败、预测错误和策略弱点？ | 已有阵容换边、场景对照和旁观评分。策略换边待接入 |
| [06 · 脚本演进](06-evolution.md) | 如何从失败提出一个候选，决定保留或撤回？ | [斧王打磨流程](experiments/axe-pipeline.md)已接入回归、完整局撤退对照、[15 分钟对线试验](experiments/axe-pipeline.md#lane)和批次复核。候选生成与正式切换仍需人工 |
| [07 · Rust 战斗计算](07-combat-engine.md) | 技能何时命中、实际扣多少血、目标会不会死？ | 已验证限定组合及旁观预测。多英雄连续战斗为设计 |
| [08 · 世界状态与感知](08-world-state.md) | 目标不见了，还能相信哪些信息？ | 设计约定。依据视野、身份、采样与时钟实验 |
| [09 · 英雄行为与策略](09-hero-strategy.md) | 英雄何时补刀、出装、配合、追击或撤退？ | 斧王已接入[多核风险评估与装备操作](experiments/axe-multicore.md)。祸乱之源仅在隔离场景参与跟进 |
| [10 · 团队战术与协作](10-team-strategy.md) | 五个人怎样分路、分资源、集火和回防？ | 设计约定。已有双人跟进和十人集合建议，尚无自主五人战绩 |
| [11 · 行为组合](11-behavior-composition.md) | 如何拆分 1–5 号位、局势阶段、通用任务与英雄能力？ | [发育、撤退和先手](11-behavior-composition.md#shared)已接入斧王。三人开雾与两人留守有离线测试 |
| [12 · 场景与位置对照](12-scenarios.md) | 各个时间点遇到具体场景，1–5 号位分别怎么做？ | 13 个时段、96 个场景、18 项能力。已核 128 名英雄基础标签，10 个配置示例 |

**按问题阅读。** 初次复现实验看 04 → 05。先看 11 理解任务如何复用，查 12 看各位置的具体选择，再看 01 → 08 → 09 开发英雄，或看 02 → 10 开发团队。补丁后伤害变化看 03 → 07。审查一次修改看 05 → 06。文中的「已实测」只覆盖标明的构建和条件，「设计约定」给实现者明确规则，「待验证」列出还缺的证据。

<a id="inputs"></a>

## 一次决策怎样走完整条路径

```text
Valve 客户端与官网 → 03 版本快照 ──────────┐
本队 Lua → 01 观测 → 08 本队状态 ─────────┤
                                        ↓
                    02 调度 → 10 团队任务 ⇄ 09 英雄候选
                                              ↓
                                      07 只算候选后果
                                              ↓
                 01 本地复查、执行与回执 ← 02 发布意图
                         ↓
         04 归档对局与服务器事件 → 05 赛后核对 → 06 下一版脚本
```

每一版计划只用本队在截止时已收到的信息。服务器事件进入赛后核对。队伍决定共同目标与分工，英雄提出能执行的动作，计算库返回后果，Lua 保留最后的否决权。通信中断时，当前英雄仍能自保。Python 用于数据准备、启动与复盘，局内决策由 Lua 和 Rust 承担。

**贯穿示例。** [计划 42](02-architecture.md#receipts)来自 2 号玩家第 184 次观测。目标 17 在跳刀落地后消失。08 把它转为历史记录，09 确认位移并取消吼，10 解除队友的跟进任务，05 只记一次成功跳刀和一次提交前取消。示例编号用于解释协议，真实运行编号见[实验索引](experiments/README.md)。

<a id="p0"></a>

## 开发顺序和通过条件

| 阶段 | 可交付结果 | 进入下一阶段前要核对 |
| --- | --- | --- |
| P0 · 环境与往返 | [真实换边](04-simulation.md#two-games)、[单人断连实验](01-bot-api.md#decision) | 赛果可复核。旧指令不给新动作授权。恢复后只接受新观测。两类实验各有记录 |
| P1 · 单英雄 | [斧王完整行为](09-hero-strategy.md#acceptance) | 独立完成一局的对线、成长、参战和撤退。抽取决策能还原当时输入、选择和回执 |
| P2 · 五人协作 | [五人任务与战术](10-team-strategy.md#acceptance) | 一队五人实际执行分工。成员死亡、计划取消、目标进雾时无重复动作或越权读数 |
| P3 · 策略迭代 | [策略换边](05-evaluation.md#policy-pair)与[版本审查](06-evolution.md#review) | 实测两套策略确实换边，有独立样本、异常分母、性能对照和可恢复的基线 |

当前进入 P1。先检查[斧王完整局记录](experiments/axe.md)，再按 09 的验收表补足发育与战斗能力。P0 的单项通过不等于后续阶段通过。设计变动先更新负责该规则的专题。实测补充到实验记录，注明版本、命令、成功和失败样本，再更新本页证据。

## 参考实现与取舍

- [Valve Bot Scripting](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting) 和官方客户端是接口与游戏数值的起点。差异按 [03](03-metadata.md) 处理。
- [OpenHyperAI](https://github.com/forest0xia/dota2bot-OpenHyperAI/tree/cb814c6c8dc51ed08045d6efd9f4a48147992711) 提供真实对战基线。[d2ai](https://github.com/2aius/d2ai) 供本机通信参考。
- [dragonghy/dota2bot](https://github.com/dragonghy/dota2bot/tree/6b889a903c254e62acf246c4be401114a67ff9b0/tools/batch_test) 供批量测试与策略分队参考。[ImmortalAI](https://github.com/ahsan2313rcc/immortal-dota2-bots/tree/6fa0b990ff34ba785cf93767bb59fd0e2b86dc95/bots/ImmortalAI) 供集火、伤害与追击规则参考。二者均不作为数值更新源。
- [dota2-env](https://github.com/Passerby/dota2-env/tree/ef92a74357bf88fe88128cdb0186f9f5291da172) 提供跨平台启动思路。当前复现实验以 Linux 为准。
