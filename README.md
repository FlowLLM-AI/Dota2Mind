# Dota2Mind

**A Rust and Lua engine for autonomous Dota 2 bots.**

Dota2Mind aims to coordinate five heroes in a local Dota 2 lobby. Lua handles immediate actions inside the game. A local Rust process evaluates team plans and compares possible outcomes across CPU cores.

**Status · Environment validation.** The [Linux runner](scripts/linux/README.md) plays headless OpenHyperAI 5v5 matches, records winners, swaps lineups and checks parallel throughput. In a separate [Axe test](docs/01-bot-api.md#decision), Rust decides whether to initiate or retreat. A [ten-hero experiment](docs/02-architecture.md#bridge) verifies shared team plans without issuing orders. A [two-hero test](docs/02-architecture.md#duo) verifies that Bane follows Axe’s taunt and cancels on retreat or loss of vision. A [timing experiment](docs/02-architecture.md#tactics) uses Brain Sap’s cooldown to choose whether Axe jumps now, waits or retreats.

[中文设计文档](docs/design.md) · [01 · Bot API](docs/01-bot-api.md) · [02 · 框架与决策](docs/02-architecture.md) · [03 · 元数据与更新](docs/03-metadata.md) · [04 · 对战环境](docs/04-simulation.md) · [05 · 评测与复盘](docs/05-evaluation.md) · [06 · 脚本演进](docs/06-evolution.md) · [07 · 战斗计算](docs/07-combat-engine.md) · [Linux 环境验证记录](docs/linux-validation.md) · [First experiment](docs/design.md#p0) · [Repository issues](https://github.com/FlowLLM-AI/Dota2Mind/issues)

A [full-match observer](docs/shadow.md) checks Rust forecasts for Brain Sap, Culling Blade, teammate follow-up and incoming damage against server events. OpenHyperAI retains control of all ten heroes.

## How a decision works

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

| Milestone | What it should demonstrate |
| --- | --- |
| P0 · Bridge | One hero exchanges messages with Rust and keeps acting through timeouts. |
| P1 · One hero | Axe can lane, farm, fight and retreat. A recorded decision can be replayed offline. |
| P2 · One team | Five heroes coordinate targets and objectives using only their team's observations. |
| P3 · Evaluation | Repeated matches measure playing strength, response latency and scaling across CPU cores. |

## 项目简介

Dota2Mind 的目标是让五个机器人在 Dota 2 本地房间里配合打完整局比赛。Lua 负责读取局面、执行动作和紧急避险，Rust 负责团队决策和多核并行推演。

目前已在 Linux 上跑通 OpenHyperAI 无界面 5v5 自动结算、换边和多实例测试。[斧王测试](docs/01-bot-api.md#decision)验证了 Rust 下发进攻与撤退意图、Lua 处理过期响应和断连。[十人测试](docs/02-architecture.md#bridge)验证了双方分队共享集合建议。[双人测试](docs/02-architecture.md#duo)验证了斧王控住目标后队友跟进，以及撤退和失去视野时取消旧指令。[先手评分](docs/02-architecture.md#tactics)已在双人场景中根据技能冷却选择立即跳、等待或撤退。五人实战仍在开发。详见[完整对战实测](docs/full-matches.md)和[设计文档](docs/design.md)。
