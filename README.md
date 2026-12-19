# Dota2Mind

**A Rust and Lua engine for autonomous Dota 2 bots.**

Dota2Mind aims to coordinate five heroes in a local Dota 2 lobby. Lua handles immediate actions inside the game. A local Rust process evaluates team plans and compares possible outcomes across CPU cores.

**Status · Environment validation.** The [Linux setup](scripts/linux/README.md) prepares SteamCMD and checks the game files. The first engine milestone is a one-hero test of the Lua–Rust connection. There is no playable Dota2Mind bot or benchmark result yet.

[中文设计文档](docs/design.md) · [Linux 环境验证记录](docs/linux-validation.md) · [First experiment](docs/design.md#p0) · [Repository issues](https://github.com/FlowLLM-AI/Dota2Mind/issues)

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

项目目前处于设计阶段。第一步是实测游戏与本地 Rust 服务之间的通信延迟，并验证断连时英雄仍能行动。详见[设计文档](docs/design.md)。
