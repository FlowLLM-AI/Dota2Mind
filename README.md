# Dota2Mind

**A Rust and Lua engine for autonomous Dota 2 bots.**

Dota2Mind aims to coordinate five heroes in a local Dota 2 lobby. Lua handles immediate actions inside the game. A local Rust process evaluates team plans and compares possible outcomes across CPU cores.

[中文设计索引](docs/design.md) · [实验记录](docs/experiments/README.md) · [Linux 运行指南](scripts/linux/README.md) · [Issues](https://github.com/FlowLLM-AI/Dota2Mind/issues)

**Status · Controlled execution and live evaluation.** The [Linux runner](scripts/linux/README.md) plays headless 5v5 matches, records winners and swaps lineups. In the [Axe pilot](docs/experiments/axe-multicore.md), Dota2Mind handles Radiant player 2 and OpenHyperAI plays the other nine heroes. Baseline matches keep all ten under OpenHyperAI. A [read-only observer](docs/experiments/shadow.md) compares Rust forecasts with actual damage and death events.

In isolated trials, [Axe](docs/01-bot-api.md#decision) follows Rust instructions and handles disconnects. [Axe and Bane](docs/02-architecture.md#duo) coordinate a follow-up after a confirmed taunt. [Ten heroes](docs/02-architecture.md#bridge) receive team plans without acting on them. Autonomous five-hero control and strategy win-rate comparisons are planned.

## 设计专题

| 从哪里开始 | 设计文档 |
| --- | --- |
| 读取游戏和组织计算 | [01 · Bot API](docs/01-bot-api.md) · [02 · 架构与多核决策](docs/02-architecture.md) · [03 · 元数据与更新](docs/03-metadata.md) |
| 跑对局和比较版本 | [04 · 对战环境](docs/04-simulation.md) · [05 · 评测与复盘](docs/05-evaluation.md) · [06 · 脚本演进](docs/06-evolution.md) |
| 计算战斗后果与建立感知 | [07 · Rust 战斗计算](docs/07-combat-engine.md) · [08 · 世界状态](docs/08-world-state.md) |
| 从一个英雄到一支队伍 | [09 · 英雄行为](docs/09-hero-strategy.md) · [10 · 团队战术](docs/10-team-strategy.md) · [11 · 位置、阶段与能力](docs/11-behavior-composition.md) · [12 · 五人场景表](docs/12-scenarios.md) |

## How the proposed decision loop works

Imagine Axe is close enough to initiate a fight. The team needs to decide whether to engage, wait for an ally, or retreat. Rust compares those options using what the team can see. Lua checks the actual target, range, cooldowns and danger again before committing.

If the target disappears or the response arrives too late, the bot discards the plan. It can still react locally while the next decision is being computed.

```mermaid
flowchart LR
    G[Dota 2 local lobby] -->|Bot API| L[Lua per hero]
    L -->|Visible observations| W[Team snapshot]
    subgraph R[Local Rust process]
        W --> P[Parallel plan evaluation]
        P --> T[Team decision]
    end
    T -->|Time-limited intent| L
    L -->|Validated actions| G
```

## Development plan

See the [acceptance criteria](docs/design.md#p0) for each milestone.

| Milestone | What it should demonstrate |
| --- | --- |
| P0 · Bridge | One hero exchanges messages with Rust and keeps acting through timeouts. |
| P1 · One hero | Axe can lane, farm, fight and retreat. A recorded decision can be replayed offline. |
| P2 · One team | Five heroes coordinate targets and objectives using only their team's observations. |
| P3 · Evaluation | Repeated matches measure playing strength, response latency and scaling across CPU cores. |

## 项目简介

Dota2Mind 的目标是让五个机器人在 Dota 2 本地房间里配合打完整局比赛。Lua 负责读取局面、执行动作和紧急避险，Rust 负责团队决策和多核并行推演。

目前 Linux 已跑通无界面 5v5、自动结算、阵容互换和四路并发。[打磨流程](docs/experiments/axe-pipeline.md)把历史复盘、对照实战和复核串成一个命令。[单英雄模式](scripts/linux/README.md#axe)由 Dota2Mind 操作斧王，其他九名英雄由 OpenHyperAI 控制。[Rust 多核推演](docs/experiments/axe-multicore.md)比较后撤和继续作战的风险，Lua 在下令前复查目标与装备。[共享任务](docs/11-behavior-composition.md#shared)已拆出发育、撤退和先手，三人开雾目前只做离线分工。[阵容换边](docs/experiments/full-matches.md)验证运行能力，[旁观复盘](docs/experiments/shadow.md)衡量预测效果。两项都不能证明 Rust 接管后会提高胜率。

第一次复现可从[安装与加速记录](docs/experiments/linux-validation.md)开始。只想了解一次跳吼如何从观测走到动作，可以直接读[计划 42](docs/02-architecture.md#receipts)。
