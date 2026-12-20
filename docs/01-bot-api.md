# 01 · Dota 2 Bot Scripting API

[设计文档](design.md) · [原生接口](#native) · [OpenHyperAI 源码](#oha) · [Dota2Mind 设计](#adapter) · [实测与待验收项](#checks)

斧王能看见敌人，就该跳过去吼吗？**看得见、值得打、现在能出手**是三个不同的问题。首版计划让 Lua 保留可见信息，Rust 判断是否值得打，Lua 在出手前再核对一次。

**当前进度。** [04 的 Linux 完整对战](full-matches.md)由 OpenHyperAI 决策，Rust 只做回显。01 已在真实对局中对照附近英雄查询、回调共享状态和斧王技能读数。下面的 `observe`、`step` 与跳吼回执仍是设计，不能凭 HTTP 回包确认执行成功。

| 想查什么 | 去哪里看 | 读到的内容 |
| --- | --- | --- |
| 游戏提供什么 | [Valve 官方介绍](https://www.dota2.com/700/other/) · [Valve Bot Scripting 原文](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting) | 本地房间机器人使用的 Lua 接口。本文只讨论 Bot Scripting。 |
| 参数和返回类型 | [ModDota 函数表](https://docs.moddota.com/lua_bots/) · [可检索的 JSON 快照](https://github.com/ModDota/API/blob/570fff43db9165e24a745cc511a9f3562d8f30a8/_data/lua_bots.json) | 社区整理的签名，便于按函数名查找。`variant` 的字段和调用限制需要在目标构建上验证。 |
| 别人的机器人怎么用 | [OpenHyperAI 源码](https://github.com/forest0xia/dota2bot-OpenHyperAI/tree/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots) · [项目接口笔记](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/docs/BOT_API_REFERENCE.md) | 下文按提交 `cb814c6` 追踪。项目可以改写与原生接口同名的函数。 |
| 我们怎样接入 | [实际回显代码](../scripts/linux/probe/observe.lua) · [接口对照代码](../scripts/linux/probe/api.lua) · [动作设计](#adapter) | 分清已有代码、观测到的事实和后续接口约定。 |

<a id="native"></a>

## 1. 原生接口 · 从哪里开始读

### 游戏调用脚本

先看回调所在的文件。同名的 `Think()` 在选人阶段和战斗模式里负责不同的事。下表链接指向 OpenHyperAI 对应入口，方便对照。

| 脚本入口 | 作用 | Dota2Mind 的约定 |
| --- | --- | --- |
| [hero_selection.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/hero_selection.lua#L940-L1035) 的 `Think()`、`UpdateLaneAssignments()` | 选人、分路 | 记录实际选中的英雄和位置。进入对局后再绑定英雄对象。 |
| [mode_farm_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L57-L66) 的 `GetDesire()`、[Think()](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L477-L490) | 表达模式意愿、执行当前模式 | 评分只读状态。执行时由统一入口处理移动、攻击与避险。 |
| [ability_item_usage_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8376-L8392) 的 `AbilityUsageThink()`、`ItemUsageThink()` | 英雄技能、主动装备 | 跳刀和吼共享同一份动作进度，两个回调不能各自发起一套连招。 |
| [item_purchase_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/item_purchase_generic.lua#L439-L454) 的 `ItemPurchaseThink()` | 购买物品 | 每次购买保留返回结果，核对库存后再推进购买清单。 |
| [bot_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/bot_generic.lua#L14-L21) 的 `MinionThink(hMinionUnit)` | 处理随从。该版本这个文件只定义随从回调 | 显式区分当前英雄和传入的随从，分别记录动作。 |

游戏决定何时调用脚本。一次模式评分、一次技能回调和一次网络响应不能当作同一个时刻。首版不依赖固定帧率，也不假设装备回调一定先于技能回调。

**两个执行环境。** 选人、技能、物品、模式属于 Bot 脚本。用于采集胜方的 [result.lua](../scripts/linux/probe/result.lua) 在独立的服务端游戏脚本环境监听事件。服务端结算信息只用于裁判和复核，不作为机器人的观测输入。

### 脚本读取游戏

`GetBot()` 是全局函数，返回当前机器人的游戏对象。Lua 用 `bot:GetHealth()` 读取这个对象的生命值。以下用 `u` 表示单位，用 `s` 表示技能或物品。对象句柄只留在 Lua，发给 Rust 的是普通数值、坐标和本局标识。

| 想知道什么 | 原生 Lua 调用示例 | 读数边界 |
| --- | --- | --- |
| 谁在行动 | `GetTeam()`、`GetBot()`、`bot:GetPlayerID()`、`bot:GetUnitName()` | 玩家 ID 表示控制者。英雄名表示类型。二者均不能唯一识别场上的分身。 |
| 何时看到 | `DotaTime()`、`RealTime()` | 前者按游戏秒记录，保留开局前负值。后者用于测本机耗时，暂停和倍速下单独校验。 |
| 单位现状 | `u:CanBeSeen()`、`u:IsAlive()`、`u:GetLocation()`、`u:GetHealth()`、`u:GetMana()`、`u:GetLevel()` | 先确认对象仍有效、敌人当前可见，再取实时字段。看不见时血量未知，不能写成 0。 |
| 周围有哪些人 | `bot:GetNearbyHeroes(1200, true, BOT_MODE_NONE)` | 以调用者为圆心，示例半径 1200，`true` 查敌方，`BOT_MODE_NONE` 不按模式筛选。只代表这次局部查询。 |
| 对线环境 | `bot:GetNearbyLaneCreeps(1200, true)`、`bot:GetNearbyTowers(1200, true)`、`GetLaneFrontLocation(team, lane, 0)` | 前两项找附近敌兵和塔。兵线前沿是位置估计，不能据此断定塔下安全。 |
| 敌人去了哪里 | `GetHeroLastSeenInfo(player_id)` | 读取历史记录前检查是否有结果。[OpenHyperAI 示例](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L4151-L4168)读取 `info[1].location` 和 `time_since_seen`，时间阈值属于策略。 |
| 吼有多大范围 | `bot:GetAbilityByName("axe_berserkers_call")`、`s:GetLevel()`、`s:GetSpecialValueInt("radius")` | 先确认技能存在且已学习。小数参数用 `GetSpecialValueFloat`。对照版本快照核验天赋是否已计入，防止重复相加。 |
| 跳刀能否用 | `bot:GetItemInSlot(slot)`、`s:GetName()`、`s:GetCooldownTimeRemaining()`、`s:IsFullyCastable()` | 区分未持有、不在可用栏、冷却中和可尝试。释放前还要检查被控状态、落点和距离。 |
| 当前在做什么 | `bot:GetTarget()`、`bot:GetAttackTarget()`、`bot:IsCastingAbility()`、`bot:IsChanneling()`、`bot:NumQueuedActions()` | 指定目标、正在攻击的单位和排队动作分别记录。队列为空也不能证明上次动作成功。 |

**先核对调用者。** 只读当前机器人或它控制的随从的动作队列。每次回调先用 `GetBot()` 确认当前玩家。上一版探针曾经重新加载整个入口，导致 3 号玩家查询 4 号玩家的队列，回显却仍成功。[对照实验](openhyperai-compatibility.md)重现了 34,127 条队列警告。现在把采样代码插到原入口的 `return X` 前，保留各回调的作用域。

**分开记录两种时间。** 游戏时间描述世界状态，可能从选人倒计时切换到赛前负值。用递增的 `seq` 排序，不能只按 `DotaTime()` 排序。用 `RealTime()` 的差值测往返时间。调用 `CreateHTTPRequest(":4101")` 时发送的是 `team`、`id`、`seq`。当前每局有独立的回环地址空间，跨局分析还要加运行目录中的对局 ID。

### 脚本向游戏下指令

| 操作 | 原生 Lua 调用示例 | 下个回调确认什么 |
| --- | --- | --- |
| 移动 | `bot:Action_MoveToLocation(pos)` | 位置是否接近目标。区分绕路、被控和指令被替换。 |
| 攻击一次 | `bot:Action_AttackUnit(target, true)` | 攻击目标是否一致，是否实际出手。目标掉血也可能来自队友。 |
| 对地点用跳刀 | `bot:Action_UseAbilityOnLocation(blink, pos)` | 实际落点、位移和物品冷却。后续范围以真实落点为准。 |
| 无目标施法 | `bot:Action_UseAbility(call)` | 分开记录吼是否放出、是否影响预期敌人。 |
| 对单位施法 | `bot:Action_UseAbilityOnEntity(ult, target)` | 目标仍有效且可被选中。斩杀成功可能重置冷却，结合动作和目标状态判断。 |
| 购买 | `bot:ActionImmediate_PurchaseItem("item_blink")` | 保存这一次调用的返回值，复查物品栏和储物处。打印日志时不要再次调用购买。 |

`Action_*` 用于下达新的普通指令，`ActionPush_*` 用于插到队首，`ActionQueue_*` 用于追加到队尾。选择队列动作前先判断中间是否需要重新观察。跳刀落地后敌人可能已经走开，因此先提交跳刀，确认落点后再决定是否吼。撤销本地计划只阻止后续提交，已进入游戏队列的动作须另行处理。

<a id="oha"></a>

## 2. OpenHyperAI · 追踪斧王的一次吼

### 同名查询为什么会返回不同结果

假设敌方英雄在视野内，但暂时无敌。地图记录需要保留这个人，当前进攻策略却可能跳过他。沿着 `GetNearbyHeroes` 往下读，就能看到两种需求在哪里分开。

| 层次 | 具体行为 |
| --- | --- |
| 原生 `bot:GetNearbyHeroes(...)` | 按位置、阵营和模式查附近英雄。先在未加载第三方脚本的环境中记录原始结果。 |
| [OpenHyperAI 同名改写](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L226-L234) | 保存原函数。若调用者自身不可见，返回 `nil`。否则将请求半径限制到最多 1600，再调用原函数。这个上限是源码中的处理，不能由此推导引擎上限。 |
| [J.GetNearbyHeroes](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L2516-L2537) | 调用上面的单位方法，保留查询失败的 `nil`。按[有效英雄条件](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/utils.lua#L537-L552)排除无敌等单位，再排除识别出的米波分身。最后一个分身状态条件检查的是查询者 `bot`。 |
| [X.ConsiderQ](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L208-L253) | 判断技能可用性、范围、敌人是否持续施法以及当前进攻目标。代码里的 `radius - 50` 和 `radius - 90` 是两个场景的策略余量。 |

加载路径也会改变行为。[通用脚本](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L10-L12)引入 `jmz_func`，后者[加载 aba_item](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L30)，而 [aba_item 第一行](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_item.lua#L1)加载全局改写。即使调用处只写了 `bot:GetNearbyHeroes`，也要确认当前环境有没有加载这些模块。

### 从回调到施法

1. [AbilityUsageThink](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8385-L8392) 检查英雄状态和调用间隔，满足条件才调用 `BotBuild.SkillsComplement()`。这段限频属于 OpenHyperAI。
2. [斧王的 SkillsComplement](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L151-L205) 通过 [J.GetProperTarget](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L335-L358) 优先读指定目标，没有时尝试攻击目标，并过滤友方英雄和建筑。随后依次评估 R、Q、W，前一项决定出手就返回。
3. 进入 Q 的分支后，[J.GetAroundEnemyHeroList](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L3764-L3770) 再按吼的范围查询敌人。[打断分支](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L224-L239)发现满足条件的施法者时返回高意愿。
4. [调用方](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L181-L190)准备动作队列并调用 `bot:ActionQueue_UseAbility(abilityQ)`。这是无目标施法。判断时关注的敌人不会作为参数传给吼。

还要分清技能数据和策略阈值。斧王脚本会在[读取半径后按天赋追加数值](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L211-L218)。本次只测到技能等级 0 和 1，未验证天赋加成是否已经包含在读数里。不能把某次半径或 `radius - 50` 固化为版本元数据。

同样，OpenHyperAI [改写的 GetHealth](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L408-L427) 在目标不可见时返回 666。先检查可见性，不能根据血量是否等于 666 反推可见性。真实血量也可能刚好是这个值。

<a id="adapter"></a>

## 3. Dota2Mind · Lua 只暴露两个操作

| 拟定操作 | 输入和输出 | 唯一职责 |
| --- | --- | --- |
| `observe(bot)` | 当前英雄 → 可序列化的观测 | 读取局面。保留视野、时间和查询范围，不提前删掉暂时打不了的敌人。 |
| `step(bot, intent)` | 当前英雄和最新意图 → 动作回执 | 用最新状态检查意图，最多提交一个动作。下次回调先确认上一步，再决定是否继续。 |

每个英雄只维护一份执行进度。网络回调只保存响应，Rust 收到带来源和时间的观测后比较先手、等待和撤退。独立的 Dota2Mind 机器人直接调用原生 API，避免全局改写方法。下面约定的意图和回执字段由 02 通信协议统一定义。

**谁可以发指令？** 同一套跳吼指定一个执行入口，首选 `AbilityUsageThink()`。在连招结束或取消前，装备回调不单独使用跳刀，模式回调不覆盖当前施法。紧急撤退可以抢占，先撤销剩余阶段再移动。技能和物品回调已能通过当前英雄对象交换序号，尚未验证模式回调、死亡重生和控制权切换时的状态延续。

### 观测示例 · 把未知和空列表分开

下面只演示 `observe` 中的附近敌人查询。传入的 `bot` 是当前回调确认有效的己方英雄。`unit_id` 由 Lua 在本局内分配，输入是本次读到的单位句柄。

```lua
local function nearby_enemies(bot, unit_id)
    local units = bot:GetNearbyHeroes(1200, true, BOT_MODE_NONE)
    if type(units) ~= "table" then
        return nil, "query_unavailable"
    end

    local result = {}
    for _, u in pairs(units) do
        if not u or u:IsNull() then return nil, "invalid_handle" end
        if u:CanBeSeen() and u:IsAlive() then
            local p = u:GetLocation()
            local id = unit_id(u)
            if not p or not id then return nil, "incomplete_observation" end
            result[#result + 1] = {
                id = id,
                position = { p.x, p.y },
                hp = u:GetHealth(),
                invulnerable = u:IsInvulnerable()
            }
        end
    end
    return result
end
```

- **查询失败。** 返回 `nil` 和原因。本轮省略 `visible_enemies`，接收端将缺失字段视为未知，保留带时间的历史记录。禁止把上次位置当作当前可见位置。
- **查询成功但无人。** 空表在 JSON 中明确编码为 `[]`。它只说明该英雄这次在 1200 范围内没有看到存活敌方英雄。队友可能仍看得见范围外的敌人。
- **单位身份。** 同一存活单位在本局内使用稳定标识。五个英雄共享目标前要验证跨回调、跨英雄能否可靠对应。无法匹配时保留来源英雄和本地编号，禁止仅凭英雄名或玩家 ID 合并。旧对象失效时废弃映射，执行前必须重新找到有效对象。

示例遇到失效句柄、缺少坐标或无法分配标识时，整次查询标为未知。明确不可见或已死亡的单位不放入当前可见列表。可见但无敌的单位仍保留，是否攻击由后续决策判断。序列化时需单独验证空数组编码。

### 动作示例 · 斧王跳吼

假设第 184 次观测产生了计划 42，目标为单位 17，跳刀落点为 `[850, 320]`。目标是决定要不要吼的依据，落点是跳刀的参数。将这两件事分开，才能在敌人移动时取消后半段。

| 阶段 | 当前回调如何处理 | 不满足条件时 |
| --- | --- | --- |
| 接受计划 | 核对协议版本、对局、阵营、英雄、序号和有效期。先处理本地紧急避险。 | 过期、重复和身份不符的响应不能触发动作。 |
| 提交跳刀 | 检查目标可见、跳刀可用、落点距离和通行性。提交一次地点施法，记下起点和冷却。 | 未出手就取消，写明原因。 |
| 确认落地 | 观察实际位移和冷却。没有足够证据时等待下次回调，不重复跳。 | 等待超时记为结果未知。不能把预期落点当成实际位置。 |
| 决定是否吼 | 重新读取技能、沉默状态、当前目标和实际距离。计划仍有效且目标在范围内才提交一次吼。 | 目标进雾、离开范围或计划失效时取消后续动作，保留跳刀已执行的事实。 |
| 确认效果 | 分别核对施法与命中。即使后来收到新计划，也要给已提交的动作补记结果。 | 无法确认就记未知。不得靠重发技能验证上一次是否成功。 |

**防止重复。** 请求用 `(match, team, bot, seq)` 去重，动作按 `(match, team, bot, plan_id, 阶段)` 去重。一次跳吼期间，更新同一计划的序号不能重置跳刀进度。若同一目标需要再次发起连招，分配新的计划编号。

**区分时限。** 新动作只能在当前意图有效时提交，有效期从请求发出算起。等待已发动作的证据使用独立的确认时限。即使意图已经过期，仍然要观察前一步的结果。首轮 150 ms 是实验参数，需测量落地后还有多少时间留给吼。

**回执按阶段记录。** `submitted` 表示已调用游戏接口，`observed` 表示看到了该步的效果，`cancelled` 表示该步在提交前取消，`unknown` 表示提交后证据不足。例如第 185 次观测可以回传同一计划的两个结果。两条都关联 `source_seq=184` 和 `plan_id=42`，跳刀记 `observed`，吼因目标进雾记 `cancelled`。迟到的 `submitted` 不得覆盖已确认的结果。

下面把 `step` 中最容易出错的判断抽出来。它只决定下一步，便于离线测试。`ready` 汇总技能、距离、目标和自身状态的复查结果。任何一项未知，都不能出手。

```lua
local function after_blink(progress, now_ms, ready)
    if progress.phase ~= "landed" then return "skip" end
    if now_ms >= progress.expires_ms or ready ~= true then
        progress.phase = "cancelled"
        return "cancel"
    end
    progress.phase = "issuing_call"
    return "cast"
end
```

只有确认落地时才能从等待跳刀的阶段进入 `landed`。重复回执不得让进度倒退。`cast` 只交给当前执行入口消费一次，调用 `bot:Action_UseAbility(call)` 后再记 `submitted`。若调用中断且无法确定是否送达，记 `unknown`，不自动重试。

<a id="checks"></a>

## 4. Linux 无界面实测与待验收项

2026-12-20，游戏构建 `27523821`，OpenHyperAI `cb814c6`。沿用 [04 的固定阵容](04-simulation.md)，把天辉 2 号玩家的钢背兽换成斧王。每局限时 135 秒，每名存活英雄约每 10 个游戏秒采样一次，只统计正式开局后发出的请求。第一场诊断只记录了笼统的 `invalid`，下表只计入随后两场细分状态的复测。

```bash
bash scripts/linux/smoke.sh --api --timescale 32
bash scripts/linux/smoke.sh --api --timescale 16
```

同一英雄在同一次技能回调里，依次调用 OpenHyperAI 改写前保存的函数、改写后的单位方法和 `J.GetNearbyHeroes`。三次都查 1200 范围的敌方英雄，不按模式筛选。比较排序后的玩家编号和状态标记，保留重复项。这个办法能对照当前脚本里的三层行为，不能代替完全不加载 OpenHyperAI 的独立原生基线，也不能证明两个句柄指向同一实体。

| 请求倍速 | 匹配回包 / 采样 | 原函数与同名方法不同 | 同名方法与 J 层不同 | 含不可见对象 | 队列非空 | 吼已学习 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 32× | 477 / 477 | 0 | 7 | 3 | 2 | 31 |
| 16× | 452 / 452 | 0 | 3 | 0 | 1 | 29 |

**哪些人会从列表里消失？** 10 次差异中，7 次涉及可见但无敌的单位，3 次涉及读数时已不可见的对象。下表摘自 32× 复测。数字表示玩家编号，后缀 `i` 表示无敌，`hidden` 表示读取时不可见，`-` 表示空表。每行是一名英雄的一次查询，不能按人数或独立事件累计。

| 游戏秒 | 观察者 ID | 原函数和同名方法 | J 层 | Dota2Mind 应记录 |
| ---: | ---: | --- | --- | --- |
| 90.00 | 4 | `hidden` | `-` | 当前没有可见目标。不能用这个句柄继续读敌人血量。 |
| 160.00 | 4 | `7,hidden` | `7` | 保留 7 号的可见观测。另一对象的实时信息未知。 |
| 280.03 | 3 | `6i` | `-` | 6 号仍可见，标记无敌。不能据此认定周围无人。 |
| 340.03 | 3 | `5i,6` | `6` | 两人都在视野中，能否攻击另行判断。 |

**回调能否共享进度？** [探针](../scripts/linux/probe/api.lua)在英雄对象上保存技能采样序号，物品回调读回并写入玩家编号及调用计数。929 次采样均读到同一玩家、增长的物品回调计数和上次技能采样序号。只证明这两类回调在本次测试中可以交换状态。无法由此推出每帧的先后次序，也未验证重生后是否保留未完成计划。

**技能对象存在就能吼吗？** 斧王的 93 次采样中有 33 次读到等级 0、半径 0，60 次读到等级 1、半径 315。后者有 12 次仍在冷却。等级、半径、可施放状态和是否命中需要分开记录。测试没有主动下达跳吼指令，不能将冷却采样次数当成施法次数。

两场脚本异常、跨单位调用和视野警告均为 0。另有 15 条引擎拒单。查 [04 的完整局](full-matches.md)可以看到同样的区别。通信、脚本健康和动作执行结果是三个独立指标。

### 尚未覆盖的场景

| 测试 | 检查点 |
| --- | --- |
| 视野与范围 | 让目标走出查询半径、进入迷雾、重新出现。分别记录本人和队友的观测，历史位置不得触发单位施法。 |
| 同名函数 | 增加不加载第三方脚本的原生基线，单独验证分身、空查询、不同半径和查询失败。 |
| 单位身份 | 两名队友同时看到同一目标，再加入同名幻象。核对真身能否对齐、不同单位是否被错误合并。死亡重生后重新验证映射。 |
| 回调与队列 | 记录多个回调对同一计划的竞争。重复送达后，在落地前后分别触发撤退，每个阶段最多提交一次，撤退后不再执行旧计划。 |
| 结果不明 | 让施法被打断、目标离开范围或斩杀后冷却重置。检查“提交、施法、命中”是否能分开解释。 |
| 本机通信 | [无界面环境](04-simulation.md)已验证回环请求。后续注入延迟、重复与断连，确认网络故障时仍能避险。 |
