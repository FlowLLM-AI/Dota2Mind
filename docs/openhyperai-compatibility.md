# OpenHyperAI 与 Dota2Mind 回调问题排查

[返回 Linux 验证记录](linux-validation.md) · 2026-12-20 · Linux 无界面 5v5

**两个空技能对象来自 OpenHyperAI。大量队列警告来自 Dota2Mind 的测试入口。** 在修正入口前，之前的回显结果仍能说明 Lua 可以与 Rust 通信，但不能据此评估 OpenHyperAI 原版的行为、警告频率或对战强度。

| 现象 | 归属 | 最直接的证据 |
| --- | --- | --- |
| 敌法师的 `CounterSpellAlly` 为空 | OpenHyperAI 英雄脚本 | 关闭探针仍复现。该局实际技能列表没有友军反制，脚本直接调用了空对象。 |
| `NumQueuedActions` 高频警告 | Dota2Mind 的 `dofile` 包装方式 | 原版入口 0 条，旧探针 34,127 条，保留原入口并采样 0 条。 |
| Kez 升级技能时 `hAbility` 为空 | OpenHyperAI 通用升级逻辑 | 关闭探针仍复现。遍历技能槽时先读名字，后检查对象是否存在。 |

## 为什么队列警告会集中在两名英雄上

最初的 [135 秒测试](linux-validation.md)记录了 34,879 条警告。4 号玩家的剧毒术士占 17,430 条，9 号玩家的水晶室女占 17,407 条。换成固定阵容后，警告仍集中在 4 号和 9 号，英雄却变成暗影萨满和干扰者。因此先查**谁在替谁操作**。

1. [旧版启动脚本](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/smoke.sh#L28-L32) 把通用入口改名，换成[测试包装脚本](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/probe/ability_item_usage_generic.lua#L1-L16)。包装脚本通过 `dofile` 执行原文件，只显式接回 `AbilityUsageThink`。
2. 原文件在加载时[保存当前 bot](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L1-L12)。同一文件还定义了[物品、买活、信使和升级回调](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8376-L8428)。切换加载方式后，物品回调实际使用的 bot 可能和当前 `GetBot()` 不同。
3. 在 [ItemUsageComplement](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L968-L981) 查询队列前，比较当前玩家和闭包里保存的玩家。只在不一致时抽样打印。97 次抽样后都紧跟着相应单位的队列警告。例如当前为 3 号双头龙，实际查询 4 号暗影萨满。引擎只允许查询当前机器人或它控制的随从。
4. [刷新逻辑](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L5920-L5926)在本次全英雄选择模式直接返回缓存对象。显式重新绑定物品回调能消除队列警告，但仍要检查其他回调。实验能证明对象错配及其触发条件，无法单凭日志确定引擎内部如何存储回调。

**推荐改法**　在运行副本里保留原始 `ability_item_usage_generic.lua` 入口，在该文件最后的 `return X` 前接入采样。保存原来的 `X.AbilityUsageThink`，执行后再采样，并保持其他回调处于原来的作用域。不要靠屏蔽警告或对所有非本人对象直接返回队列长度 0 来掩盖问题。

## 敌法师为什么没有友军反制

[英雄脚本第 87 行](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_antimage.lua#L84-L89)在载入时查找 `antimage_counterspell_ally`。[技能选择](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_antimage.lua#L138-L153) 进入 [ConsiderCounterSpellAlly](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_antimage.lua#L490-L498) 后直接调用 `CounterSpellAlly:IsTrained()`。当对象不存在时，本次技能回调在这里中断。此前已经返回的其他技能分支不会触发这条错误。

核对本次游戏构建的 `scripts/npc/heroes/npc_dota_hero_antimage.txt`。第 57–62 行的第三槽是自身反制 `antimage_counterspell`，第四槽为 `generic_hidden`。第 634 行仍有友军反制的定义。**文件中能搜到技能名，不代表当前英雄拥有这个技能。** 游戏内逐次查名并枚举槽位，观察窗口内均未拿到友军反制。没有覆盖所有后期装备状态，不能据此断言该技能已永久删除。

在隔离副本里，进入该分支时重新读取对象，先检查存在性，再检查等级和可用性。只跳过这一项，其他技能仍可继续判断。

```lua
CounterSpellAlly = bot:GetAbilityByName("antimage_counterspell_ally")
if not CounterSpellAlly or not CounterSpellAlly:IsTrained()
    or not CounterSpellAlly:IsFullyCastable() then
    return BOT_ACTION_DESIRE_NONE, nil
end
```

## 另一个空对象来自 Kez

[升级逻辑](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L227-L278)遍历第 0 到 6 号技能槽。两种武器分支都在检查 `hAbility ~= nil` 前调用了 `hAbility:GetName()`。本次实际报错为第 256 行，第 232 行由静态检查发现有相同风险。把取名移到两个分支各自的非空判断内，空槽直接略过，保留后续槽位的处理。

## 如何复核

- 游戏构建 `27523821`，客户端版本 `7045`，OpenHyperAI `cb814c6`，Dota2Mind `f13fbf4`。每组各一局，使用独立脚本副本，按 [Linux 启动参数](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/smoke.sh#L35-L46) 运行，设置 4 倍速，每局限时 115 秒。所有测试仅用于定位异常，未比较胜负。
- 在[选人入口](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/hero_selection.lua#L725-L736)按玩家 ID 固定选择。0–4 号依次为敌法师、祸乱之源、钢背兽、双头龙、暗影萨满。5–9 号依次为 Kez、狼人、军团指挥官、米拉娜、干扰者。对照组只固定选人，未改技能和物品入口。
- 下表统计整个窗口的日志行数，包括赛前。错误条数不等于出错英雄数或实际失败调用次数。各组游戏进度和时长可能有差异，重点看改变一项条件后故障是否跟着出现或消失。

| 组别与设置 | 敌法师异常 | Kez 异常 | 队列警告 | 其他跨单位调用警告 |
| --- | ---: | ---: | ---: | ---: |
| A · 原版回调，无探针 | 10 | 10 | 0 | 0 |
| B · 现有 `dofile` 探针 | 10 | 0 | 34,127 | 573 |
| C · B 加物品调用点追踪 | 10 | 0 | 34,183 | 670 |
| D · B 仅补 `ItemUsageThink = original.ItemUsageThink` | 10 | 0 | 0 | 599 |
| E · 保留原始入口，在文件内采样 | 10 | 10 | 0 | 0 |
| F · E 加敌法师空值保护 | 0 | 10 | 0 | 0 |
| G · F 再调整 Kez 两处判断顺序 | 0 | 0 | 0 | 0 |

D 的 599 条警告包括 591 条信使操作和 8 条技能升级。B、C、D 没有打印 Kez 异常，不能据此判断 Kez 正常，因为这些组的升级回调也可能作用在错误的英雄上。G 在正式开局后收到 10 名英雄共 245 次采样，245 次回包内容一致。7 个实例都在进入比赛后达到限时，退出码为 124。

表中的跨单位调用只统计引擎明确报告当前机器人无权操作该单位的情况。G 另有 14 条 `GetMaxHealth` 读取不可见单位的警告，属于视野问题，本次没有定位到具体调用点。

原始日志位于实验机的 `$DOTA2_HOME/runs/diag-*/stdout.log`。按表格顺序，目录前缀依次为 `control`、`wrapper`、`trace`、`bind`、`direct`、`guard`、`both`，均带 `diag-` 和独立运行后缀。可在日志所在机器上复核计数。

```bash
for log in "${DOTA2_HOME:?请先设置数据目录}"/runs/diag-*/stdout.log; do
  awk '
    /Script Runtime Error/ && /CounterSpellAlly/ {am++}
    /Script Runtime Error/ && /hAbility/ {slot++}
    /currently running bot or its minions/ {
      if (/NumQueuedActions/) queue++
      else other++
    }
    END {printf "%s  AM=%d Kez=%d queue=%d other=%d\n", FILENAME, am, slot, queue, other}
  ' "$log"
done
```

## 后续验收

本次只在隔离副本里验证改法，仓库运行脚本和上游源码仍保持测试时的版本。先修正测试入口，在 [smoke.sh 的通过条件](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/smoke.sh#L49-L61)中单独统计跨单位警告。此前的条件会漏掉这类错误。再验证敌法师获取魔晶前后、Kez 切换武器前后的行为。最后换边跑完整局，检查物品、升级和信使指令是否由正确的英雄执行。
