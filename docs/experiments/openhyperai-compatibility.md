# OpenHyperAI 与 Dota2Mind 回调问题排查

[实验索引](README.md) · [返回 Linux 验证记录](linux-validation.md) · 2026-12-20 · Linux 无界面 5v5

**两个空技能对象来自 OpenHyperAI。大量队列警告来自 Dota2Mind 的测试入口。** 在修正入口前，之前的回显结果仍能说明 Lua 可以与 Rust 通信，但不能据此评估 OpenHyperAI 原版的行为、警告频率或对战强度。

| 现象 | 归属 | 最直接的证据 |
| --- | --- | --- |
| 敌法师的 `CounterSpellAlly` 为空 | OpenHyperAI 英雄脚本 | 关闭探针仍复现。该局实际技能列表没有友军反制，脚本直接调用了空对象。 |
| `NumQueuedActions` 高频警告 | Dota2Mind 的 `dofile` 包装方式 | 原版入口 0 条，旧探针 34,127 条，保留原入口并采样 0 条。 |
| Kez 升级技能时 `hAbility` 为空 | OpenHyperAI 通用升级逻辑 | 关闭探针仍复现。遍历技能槽时先读名字，后检查对象是否存在。 |
| `GetMaxHealth` 读取不可见目标 | OpenHyperAI 打钱和撤退逻辑 | 两局追踪共 24 条警告，均定位到目标离开视野后仍按血量做判断的三处调用。 |

## 为什么队列警告会集中在两名英雄上

最初的 [135 秒测试](linux-validation.md)记录了 34,879 条警告。4 号玩家的剧毒术士占 17,430 条，9 号玩家的水晶室女占 17,407 条。换成固定阵容后，警告仍集中在 4 号和 9 号，英雄却变成暗影萨满和干扰者。因此先查**谁在替谁操作**。

1. [旧版启动脚本](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/smoke.sh#L28-L32) 把通用入口改名，换成[测试包装脚本](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/probe/ability_item_usage_generic.lua#L1-L16)。包装脚本通过 `dofile` 执行原文件，只显式接回 `AbilityUsageThink`。
2. 原文件在加载时[保存当前 bot](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L1-L12)。同一文件还定义了[物品、买活、信使和升级回调](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8376-L8428)。切换加载方式后，物品回调实际使用的 bot 可能和当前 `GetBot()` 不同。
3. 在 [ItemUsageComplement](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L968-L981) 查询队列前，比较当前玩家和闭包里保存的玩家。只在不一致时抽样打印。97 次抽样后都紧跟着相应单位的队列警告。例如当前为 3 号双头龙，实际查询 4 号暗影萨满。引擎只允许查询当前机器人或它控制的随从。
4. [刷新逻辑](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L5920-L5926)在本次全英雄选择模式直接返回缓存对象。显式重新绑定物品回调能消除队列警告，但仍要检查其他回调。实验能证明对象错配及其触发条件，无法单凭日志确定引擎内部如何存储回调。

现在由 [stage.lua](../../scripts/linux/probe/stage.lua) 在运行副本里保留原始 `ability_item_usage_generic.lua` 入口，在该文件最后的 `return X` 前接入[采样逻辑](../../scripts/linux/probe/observe.lua)。先执行原来的 `X.AbilityUsageThink`，再采样。其他回调保留原来的作用域，引擎警告也原样保留。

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

## 七组历史对照

- 游戏构建 `27523821`，客户端版本 `7045`，OpenHyperAI `cb814c6`，Dota2Mind `f13fbf4`。每组各一局，使用独立脚本副本，按 [Linux 启动参数](https://github.com/FlowLLM-AI/Dota2Mind/blob/f13fbf407602079eeb65b3542aad632849c1d3c7/scripts/linux/smoke.sh#L35-L46) 运行，设置 4 倍速，每局限时 115 秒。所有测试仅用于定位异常，未比较胜负。
- 在[选人入口](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/hero_selection.lua#L725-L736)按玩家 ID 固定选择。0–4 号依次为敌法师、祸乱之源、钢背兽、双头龙、暗影萨满。5–9 号依次为 Kez、狼人、军团指挥官、米拉娜、干扰者。对照组只固定选人，未改技能和物品入口。
- 下表统计整个窗口的日志行数，包括赛前。错误条数不等于出错英雄数或实际失败调用次数。各组游戏进度和时长可能有差异，重点看改变一项条件后故障是否跟着出现或消失。

| 组别与设置 | 敌法师异常 | Kez 异常 | 队列警告 | 其他跨单位调用警告 |
| --- | ---: | ---: | ---: | ---: |
| A · 原版回调，无探针 | 10 | 10 | 0 | 0 |
| B · 旧版 `dofile` 探针 | 10 | 0 | 34,127 | 573 |
| C · B 加物品调用点追踪 | 10 | 0 | 34,183 | 670 |
| D · B 仅补 `ItemUsageThink = original.ItemUsageThink` | 10 | 0 | 0 | 599 |
| E · 保留原始入口，在文件内采样 | 10 | 10 | 0 | 0 |
| F · E 加敌法师空值保护 | 0 | 10 | 0 | 0 |
| G · F 再调整 Kez 两处判断顺序 | 0 | 0 | 0 | 0 |

D 的 599 条警告包括 591 条信使操作和 8 条技能升级。B、C、D 没有打印 Kez 异常，不能据此判断 Kez 正常，因为这些组的升级回调也可能作用在错误的英雄上。G 在正式开局后收到 10 名英雄共 245 次采样，245 次回包内容一致。7 个实例都在进入比赛后达到限时，退出码为 124。

表中的跨单位调用只统计引擎明确报告当前机器人无权操作该单位的情况。G 另有 14 条 `GetMaxHealth` 读取不可见单位的警告，下文单独追踪。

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

## 目标消失后为什么还会读取血量

敌人走进战争迷雾后，脚本仍可能保留目标对象。检查 `botTarget ~= nil` 只能说明对象还在。[J.GetHP](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L3692-L3701) 还要读取当前和最大生命值。[上游封装](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L408-L444)对不可见目标的当前生命值返回 666，读取最大生命值时仍会调用引擎。

在两份临时副本中给调用点加上文件名和行号，在目标不可见时记录来源，逐条比对后续警告。日志位于 `runs/diag-loc1-*/stdout.log` 和 `runs/diag-loc2-*/stdout.log`。

| 调用点 | 触发条件 | 第一次 | 第二次 |
| --- | --- | ---: | ---: |
| [打钱 983](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L982-L985) | 比较敌方英雄血量与 35% | 4 | 0 |
| [打钱 1017](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L1012-L1018) | 被小兵攻击后比较双方血量 | 3 | 13 |
| [撤退 538](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_retreat_generic.lua#L537-L540) | 比较敌方英雄血量与 35% | 4 | 0 |

只在这三处读取前要求 `botTarget:CanBeSeen()`。看不见目标就跳过依赖实时血量的分支，其他判断照常执行。没有改全局血量函数。

## 修正后的真实 5v5 回归

沿用构建 `27523821` 和快照 `cb814c6`，每次限时 135 秒，先请求 4 倍速。以下数据在优化吃树动作前采集。回包只统计正式开局后发出的请求，其他日志按整个进程计数。固定阵容两局并行，自动选人局随后启动，运行时间有重叠。

| 测试 | 匹配回包 / 请求 | P95 | 脚本异常 | 跨单位警告 | 视野警告 | 引擎拒单 | 验收 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 保留入口，补齐空值保护 | 303 / 303 | 66.5 ms | 0 | 0 | 13 | 11 | 失败 |
| 加视野检查，固定阵容 A | 313 / 313 | 25.3 ms | 0 | 0 | 0 | 8 | 通过 |
| 加视野检查，固定阵容 B | 318 / 318 | 34.8 ms | 0 | 0 | 0 | 5 | 通过 |
| 加视野检查，自动选人 | 312 / 312 | 32.3 ms | 0 | 0 | 0 | 13 | 通过 |

[验收脚本](../../scripts/linux/probe/verify.awk)按阵营、玩家、序号配对，检查双方各 5 人和指定阵容。第一轮有 10 个赛前请求在开局后才返回，若只按响应时间计数会多算。自动选人局 P99 为 222.0 ms，有长尾。回显检查不包含决策计算，也不承诺 150 ms 内执行动作。

## 为什么还会出现无效指令

引擎拒单表示动作执行时条件不满足。它和 Lua 调用其他英雄的接口、读取不可见目标、HTTP 丢包分别计数。原版回调对照局已有 10 条树失效、3 条单位死亡。另跑一局引擎自带机器人，未加载 OpenHyperAI 或测试探针，记录到 2 条单位死亡、2 条目标不可见和 1 条目标已死。该局阵容不同，只能说明这些现象也可以在引擎自带机器人上出现。

**重复吃树可在脚本侧减少。** 在 8 倍配置的追踪局中，暗影萨满于游戏时间 115.97 秒对 393 号树使用吃树，116.20 和 116.40 秒又向同一棵树下令。后两次该编号已不在附近树列表，引擎都拒绝执行。追踪代码还曾在物品为空时直接读取物品名，导致追踪局本身出现一次 Lua 异常。该局只用于定位，未计入速度对照。

[游走](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_roam_generic.lua#L152-L157)、[对线](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/override_generic/mode_laning_generic.lua#L70-L75)和[通用物品回调](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L1045-L1049)都可能发出吃树指令。在运行副本中复用 [TryTango](../../scripts/linux/probe/tango.lua)，出手前核对英雄存活、物品类型、可用状态、持续回血效果和树的编号。同一英雄对同一棵树，按走到施法距离所需时间再加 0.5 个游戏秒限制重发，最长 2.5 秒。这个窗口是可调整的经验值，移动被打断时可能推迟重试。补刀斧沿用原有逻辑。

单位死亡、物品仍在储藏处、技能冷却等拒单仍需按动作来源核对。日志中的 `account 0` 不能确定具体英雄。现已验证[完整局与自动换边](full-matches.md)，尚未逐动作验证敌法师获得魔晶前后、Kez 切换武器前后的行为。复跑方式见[运行说明](../../scripts/linux/README.md)，速度对照见[Linux 验证记录](linux-validation.md)。

## 完整局暴露的野区切换错误

2026-12-20 的首场完整局测试中，游戏进入中期后出现 `attempt to call field 'IsCampDangerous' (a nil value)`。此前 135 秒测试没有触发这个条件。

[打钱逻辑](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L580-L607)在已有目标营地时检查是否值得改道。如果新营地近了 200 个距离单位以上，就调用 `J.Site.IsCampDangerous(bot, nearest)`。[营地模块](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_site.lua#L439-L455)只负责选出最近的候选营地。快照 `cb814c6` 内搜索 `IsCampDangerous` 只找到这一处调用，缺少函数定义。

在[运行副本](../../scripts/linux/probe/stage.lua)里先检查函数是否存在。缺少风险判断时继续前往当前营地，仍允许初选营地和目标失效后的重选。可能因此多走一段路。这个处理不能替代完整的野区安全评估。诊断局单独保留，正式换边的两局使用相同的修正版本。

## 第二场诊断局的两处运行时错误

- [中立物品决策](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L6136-L6166)在使用 `item_metamorphic_mandible` 前遍历了本函数未定义的 `nEnemyHeroes`。运行副本插入吃树检查后，日志行号从 6143 变为 6147。改为使用[同一次物品回调刷新的附近敌人列表](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L964-L990)。如果取不到列表，就跳过这件物品，避免把未知风险当成零伤害。
- [距离计算的错误处理](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L86-L101)在目标无效时试图打印调用栈。游戏沙箱没有 `debug`，导致回调在返回上游约定的距离 1000 之前中断。对五处实际调用增加存在性检查。缺少调试库时保留原有返回值，逐次记录 `MIND_FALLBACK`，汇总到 `fallback_calls`。这并未消除无效目标的来源，回退次数仍需跟踪。

对生成的 Lua 副本做了 18 项断言，覆盖有无调试库、距离参数、敌方伤害、空列表、野区风险缺失与主动推进门槛。真实对局中的触发次数另见[完整对战记录](full-matches.md)。

## 四路并发出现的空坐标

同一组脚本先后换边两局都通过。随后四局中的两局分别出现 2,261 和 1,466 条 `GetUnitToLocationDistance parameter 2: expected vectorws but got void`，两局各打印 10 条 Lua 运行时异常。原始参数错误数、脚本异常数和受影响局数要分开记录。仅从同时开了四局无法推断是并发引起的。

异常栈指向 [J.GetEnemiesNearLoc](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L497-L517) 的距离计算。[花粉袋分支](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L6091-L6134)直接传入 `botLocation`，但这个变量只在其他函数中声明。取出旧版物品函数和距离函数，用相同模拟目标重现了空值。旧日志没有完整调用栈，不能证明每条错误都来自同一件物品。

改为每次读取持有者的 `bot:GetLocation()`。两处释放逻辑都按[物品分发器](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L1031-L1055)要求返回无目标类型 `'none'`。加了移动前后坐标和返回值检查，正反运行副本各通过 28 项断言。真实比赛中，每名英雄首次成功执行这项附近敌人查询后，在下一次采样打印 `MIND_POLLEN`。该记录只证明分支已执行，不能当成道具生效的证据。

## 新增观察脚本时如何复查

每次只在单局副本内插入观察代码，先核对上游版本、补丁匹配次数和 Lua 语法。再把普通对战、只回显和带预测的运行记录按同一警告类型拆开。不要把所有引擎拒单归给 OpenHyperAI。

| 现象 | 已定位的边界 | 复查入口 |
| --- | --- | --- |
| 同队第二人很少采样 | 观察模块共用采样时钟。改为每名玩家独立记录 | [双人同帧测试](../../scripts/linux/probe/test-shadow.lua) |
| 敌方幻象查询报目标非队友 | 观察器访问了队友专用方法。第四局移除该查询后此类警告为零 | [四场旁观](shadow.md)的接口警告和有效分母 |
| 物品或野区逻辑触发回退 | 没有调用栈时保留未知来源，先查对应局的原始上下文 | [启动和诊断说明](../../scripts/linux/README.md) |
| 负攻击读数导致风险回包被拒绝 | 四个历史输入均按失败保留。新观察器对每名敌人分别处理负值 | [现场记录](shadow.md)和 [Lua 反例](../../scripts/linux/probe/test-shadow.lua)，修复尚未用新完整局复测 |
