# 01 · Dota 2 Bot Scripting API

[设计文档](design.md) · [原生接口](#native) · [OpenHyperAI 源码](#oha) · [Dota2Mind 设计](#adapter) · [实测](#checks) · [原生查询](#native-check) · [动作与取消](#actions) · [跳吼与撤退](#blink) · [Rust 决策](#decision)

斧王能看见敌人，就该跳过去吼吗？**看得见、值得打、现在能出手**是三个不同的问题。首版计划让 Lua 保留可见信息，Rust 判断是否值得打，Lua 在出手前再核对一次。

**当前进度。** [斧王完整局](experiments/axe.md)通过 `bot_axe.lua` 单独接管天辉 2 号，其他九人仍由 OpenHyperAI 决策。[阵容换边](experiments/full-matches.md)只做通信回显，[完整局旁观](experiments/shadow.md)还会预测技能与承伤，均不接管动作。01 用独立测试局验证了[斧王跳吼](#blink)和 [Rust 下发意图、Lua 执行与断连撤退](#decision)。通用 `observe`、`step`、执行回执回传和团队决策仍是设计。

| 想查什么 | 去哪里看 | 读到的内容 |
| --- | --- | --- |
| 游戏提供什么 | [Valve 官方介绍](https://www.dota2.com/700/other/) · [Valve Bot Scripting 原文](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting) | 本地房间机器人使用的 Lua 接口。本文只讨论 Bot Scripting。 |
| 参数和返回类型 | [ModDota 函数表](https://docs.moddota.com/lua_bots/) · [可检索的 JSON 快照](https://github.com/ModDota/API/blob/570fff43db9165e24a745cc511a9f3562d8f30a8/_data/lua_bots.json) | 社区整理的签名，便于按函数名查找。`variant` 的字段和调用限制需要在目标构建上验证。 |
| 别人的机器人怎么用 | [OpenHyperAI 源码](https://github.com/forest0xia/dota2bot-OpenHyperAI/tree/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots) · [项目接口笔记](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/docs/BOT_API_REFERENCE.md) | 下文按提交 `cb814c6` 追踪。项目可以改写与原生接口同名的函数。 |
| 我们怎样接入 | [实际回显代码](../scripts/linux/probe/observe.lua) · [接口对照代码](../scripts/linux/probe/api.lua) · [动作设计](#adapter) | 分清已有代码、观测到的事实和后续接口约定。 |

<a id="native"></a>

## 1. 原生接口 · 从哪里开始读

下文的引擎规则按 [Valve 英文页固定版本 311539](https://developer.valvesoftware.com/w/index.php?title=Dota_Bot_Scripting&oldid=311539) 核对（页面最后编辑于 2023-06-01）。章节链接方便查阅最新原文。游戏更新后，先按文档约束调用，再用[目标构建的实测](#checks)检查差异。

### 先决定接管哪一部分

按 [Valve 的默认流程](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Overview)，团队给出建议，每个英雄选择意愿最高的模式，当前模式再下达动作。例如团队希望推中，残血斧王仍可以优先撤退。脚本放在 [`game/dota/scripts/vscripts/bots/`](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Directory_Structure)。

| 接管方式 | 引擎怎么调用 | 对我们意味着什么 |
| --- | --- | --- |
| [按模块接管](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Mode_Override) | 保留团队和模式选择，按需实现模式、技能、物品等回调。 | 首版沿用这条路径，先验证一套跳吼。需要协调多个回调对同一英雄发出的指令。 |
| [完全接管](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Complete_takeover) | 在 `bot_generic.lua` 实现每帧调用的 `Think()`，所有机器人改由脚本决策。用 `bot_axe.lua` 可以只接管斧王。 | 被接管的英雄不再依赖默认团队和模式思考。移动、攻击、撤退等都要有自己的实现。 |

**判断接管范围要看函数。** OpenHyperAI 的 [bot_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/bot_generic.lua#L1-L21) 只定义了 `MinionThink`。仅凭文件名就判断它接管了所有英雄的 `Think`，会找错入口。

### 游戏何时调用脚本

同名的 `Think()` 在选人阶段和战斗模式里负责不同的事。下表左列链接到 OpenHyperAI 已有入口，中列链接到 Valve 对回调的描述。

| 脚本入口 | 作用 | Dota2Mind 的约定 |
| --- | --- | --- |
| [hero_selection.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/hero_selection.lua#L940-L1035) | [选人和分路](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Hero_Selection)期间，`Think()` 每帧处理选人，`UpdateLaneAssignments()` 在开局前每帧提供玩家与分路的对应关系。 | 记录实际选中的英雄和位置。进入对局后再绑定英雄对象。 |
| `team_desires.lua`（Valve 可选入口） | [团队意愿](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Team_Level_Desires)中 `TeamThink()` 每队每帧一次。推线、防守、发育分别返回上、中、下三路的意愿值。 | 团队建议只参与评分。不要从团队回调直接替五个英雄下指令。 |
| [mode_farm_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L57-L66) 和[执行入口](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/mode_farm_generic.lua#L464-L490) | [模式](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Mode_Override)的 `GetDesire()` 约每 300 ms 返回 0 到 1 的分数。选中时调 `OnStart()`，激活期间每帧调 `Think()`，退出时调 `OnEnd()`。 | 评分只读状态。切换模式时检查未完成的动作，不把 300 ms 当成网络请求周期。 |
| [ability_item_usage_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8376-L8418) | [技能与物品](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Ability_and_Item_usage)的 `AbilityUsageThink()`、`ItemUsageThink()` 每帧调用。信使、买活、加点也各有回调。 | 跳刀和吼共享同一份动作进度，两个回调不能各自发起一套连招。 |
| [item_purchase_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/item_purchase_generic.lua#L439-L454) | [购买](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Item_Purchasing)由独立的 `ItemPurchaseThink()` 每帧处理。 | 每次购买保留返回结果，核对库存后再推进购买清单。 |
| [bot_generic.lua](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/bot_generic.lua#L14-L21) | [随从控制](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Minion_Control)每帧对每个受控随从调用 `MinionThink(hMinionUnit)`，包括幻象、召唤物和支配单位，信使另算。 | 分开记录英雄和传入随从的动作。OpenHyperAI 在函数内部再按每个随从限频。 |

**未定义回调和提前返回有区别。** Valve 明确说明技能与物品组中缺失的回调由默认 C++ 实现处理。自己定义了 `AbilityUsageThink()` 后，即使这帧直接 `return`，也不能指望默认逻辑补一次施法。英雄专属脚本要复用通用实现时，按 [附录 A](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Appendix_A_-_Chaining_to_a_generic_implementation_in_Lua) 显式调用。首版不假设物品回调一定先于技能回调。

**两个执行环境。** 选人、技能、物品、模式属于 Bot 脚本。用于采集胜方的 [result.lua](../scripts/linux/probe/result.lua) 在独立的服务端游戏脚本环境监听事件。服务端结算信息只用于裁判和复核，不作为机器人的观测输入。

### 脚本读取游戏

查原文时按调用对象分三类。[全局函数](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#GLOBAL_FUNCTIONS)直接写 `GetBot()`，只有存在当前机器人时才使用返回对象。[单位方法](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#UNIT_SCOPED_FUNCTIONS)写作 `u:GetHealth()`，[技能或物品方法](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#Ability-Scoped)写作 `s:GetLevel()`。对象句柄只留在 Lua，发给 Rust 的是普通数值、坐标和本局标识。

| 想知道什么 | 原生 Lua 调用示例 | 读数边界 |
| --- | --- | --- |
| 谁在行动 | `GetTeam()`、`GetBot()`、`bot:GetPlayerID()`、`bot:GetUnitName()` | 玩家 ID 表示控制者。英雄名表示类型。二者均不能唯一识别场上的分身。 |
| 何时看到 | `DotaTime()`、`GameTime()`、`RealTime()` | 前两者随游戏暂停，分别表示比赛时钟、从选人开始的游戏时间。第三个从应用启动起计时，游戏暂停时仍走。 |
| 单位现状 | `u:CanBeSeen()`、`u:IsAlive()`、`u:GetLocation()`、`u:GetHealth()`、`u:GetMana()`、`u:GetLevel()` | 先确认对象仍有效、敌人当前可见，再取实时字段。看不见时血量未知，不能写成 0。 |
| 周围有哪些人 | `bot:GetNearbyHeroes(1200, true, BOT_MODE_NONE)` | 以调用者为圆心，Valve 要求半径 **小于 1600**。查敌人时必须传 `BOT_MODE_NONE`。原文描述为由近到远，[实测](#radius)发现距离读数会逆序。 |
| 对线环境 | `bot:GetNearbyLaneCreeps(1200, true)`、`bot:GetNearbyTowers(1200, true)`、`GetLaneFrontLocation(team, lane, 0)` | 前两项找附近敌兵和塔。兵线前沿是位置估计，不能据此断定塔下安全。 |
| 敌人上次在哪里 | `GetHeroLastSeenInfo(player_id)` | 同一玩家可能控制多个英雄，逐条检查 `location` 和 `time_since_seen`。[OpenHyperAI 示例](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L4151-L4168)取第一条。不能据此假设第一条一定是真身或最新记录。 |
| 吼有多大范围 | `bot:GetAbilityByName("axe_berserkers_call")`、`s:GetLevel()`、`s:GetSpecialValueInt("radius")` | 先确认技能存在且已学习。小数参数用 `GetSpecialValueFloat`。对照版本快照核验天赋是否已计入，防止重复相加。 |
| 跳刀能否用 | `bot:GetItemInSlot(slot)`、`s:GetName()`、`s:GetCooldownTimeRemaining()`、`s:IsFullyCastable()` | 区分未持有、不在可用栏、冷却中和可尝试。释放前还要检查被控状态、落点和距离。 |
| 当前在做什么 | `bot:GetTarget()`、`bot:GetAttackTarget()`、`bot:IsCastingAbility()`、`bot:IsChanneling()`、`bot:NumQueuedActions()` | 指定目标、正在攻击的单位和排队动作分别记录。队列为空也不能证明上次动作成功。 |

**可见和隐身可以同时成立。** `CanBeSeen()` 判断己方当前能否看见单位，`IsInvisible()` 描述隐身状态。隐身单位被侦测后可能仍然可见。要找 1600 以外的敌人，可从 `GetUnitList(UNIT_LIST_ENEMY_HEROES)` 取候选，先检查有效性和己方视野，再按实际距离筛选。引擎每帧至多生成一次列表，Lua 重复遍历仍有成本。

**先核对调用者。** 探针只读当前机器人的动作队列。每次回调先用 `GetBot()` 确认当前玩家。上一版探针曾经重新加载整个入口，导致 3 号玩家查询 4 号玩家的队列，回显却仍成功。[对照实验](experiments/openhyperai-compatibility.md)重现了 34,127 条队列警告。现在把采样代码插到原入口的 `return X` 前，保留各回调的作用域。

**请求如何计时。** 用 `DotaTime()` 描述局面，保留开局前负值。每名英雄用递增的 `seq` 标记请求顺序，用同一进程内两次 `RealTime()` 的差值测往返耗时。游戏暂停期间可能收到过期响应，恢复后仍需检查时限。

**HTTP 的证据来自实测。** 这版 Valve 页面中未找到 `CreateHTTPRequest` 条目。[回显探针](../scripts/linux/probe/observe.lua)通过 `CreateHTTPRequest(":4101")` 发送 `team`、`id`、`seq`，在异步回调里对照 `reply.Body` 和原请求。每局有独立的回环地址空间。跨局分析另加运行目录中的对局 ID。回显匹配只验证本机通信。

### 脚本向游戏下指令

| 操作 | 原生 Lua 调用示例 | 下个回调确认什么 |
| --- | --- | --- |
| 移动 | `bot:Action_MoveToLocation(pos)` | 位置是否接近目标。区分绕路、被控和指令被替换。 |
| 攻击一次 | `bot:Action_AttackUnit(target, true)` | 攻击目标是否一致，是否实际出手。目标掉血也可能来自队友。 |
| 对地点用跳刀 | `bot:Action_UseAbilityOnLocation(blink, pos)` | 实际落点、位移和物品冷却。后续范围以真实落点为准。 |
| 无目标施法 | `bot:Action_UseAbility(call)` | 分开记录吼是否放出、是否影响预期敌人。 |
| 对单位施法 | `bot:Action_UseAbilityOnEntity(ult, target)` | 目标仍有效且可被选中。斩杀成功可能重置冷却，结合动作和目标状态判断。 |
| 购买 | `bot:ActionImmediate_PurchaseItem("item_blink")` | 保存这一次调用的返回值，复查物品栏和储物处。打印日志时不要再次调用购买。 |

[Valve 单位接口](https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting#UNIT_SCOPED_FUNCTIONS)列出 `Action_*`、`ActionPush_*` 和 `ActionQueue_*`。可以用 `NumQueuedActions()` 读队列长度，用 `GetQueuedActionType(index)` 查排队动作类型。`Action_ClearActions(true)` 会清队列并要求停止。仅撤销 Lua 里的计划不会清除已排队的动作。

**普通移动也可能留下旧队列。** [斧王实测](#actions)中，改走撤退路线后原来排队的吼仍会放出。跳刀落地后敌人可能已经走开，因此只提交跳刀，确认实际落点后再决定是否吼。收到 Rust 的新计划时也不自动清队列，以免打断持续施法。

<a id="oha"></a>

## 2. OpenHyperAI · 追踪斧王的一次吼

### 同名查询为什么会返回不同结果

假设敌方英雄在视野内，但暂时无敌。地图记录需要保留这个人，当前进攻策略却可能跳过他。沿着 `GetNearbyHeroes` 往下读，就能看到两种需求在哪里分开。

| 层次 | 具体行为 |
| --- | --- |
| 原生 `bot:GetNearbyHeroes(...)` | 按位置、阵营和模式查附近英雄。纯原生对照应在不加载第三方脚本的环境下采集。目前的探针调用的是 OpenHyperAI 保存的原函数。 |
| [OpenHyperAI 同名改写](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L226-L234) | 保存原函数。若调用者自身不可见，返回 `nil`。否则将请求半径限制到最多 1600，再调用原函数。这个上限是源码中的处理，不能由此推导引擎上限。 |
| [J.GetNearbyHeroes](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L2516-L2537) | 调用上面的单位方法，保留查询失败的 `nil`。按[有效英雄条件](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/utils.lua#L537-L552)排除无敌等单位，再排除识别出的米波分身。最后一个分身状态条件检查的是查询者 `bot`。 |
| [X.ConsiderQ](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L208-L253) | 判断技能可用性、范围、敌人是否持续施法以及当前进攻目标。代码里的 `radius - 50` 和 `radius - 90` 是两个场景的策略余量。 |

**1600 恰好是分歧点。** [斧王脚本第 161 行](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L161)直接传 1600。改写层执行 `math.min(nRadius, 1600)` 后仍是 1600，超出了 Valve 写明的 `nRadius < 1600`。当前构建的[额外对照](#radius)能收到返回表，不能据此推断其他版本也接受该值。Dota2Mind 按严格小于处理。

加载路径也会改变行为。[通用脚本](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L10-L12)引入 `jmz_func`，后者[加载 aba_item](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L30)，而 [aba_item 第一行](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_item.lua#L1)加载全局改写。即使调用处只写了 `bot:GetNearbyHeroes`，也要确认当前环境有没有加载这些模块。

### 从回调到施法

1. [AbilityUsageThink](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/ability_item_usage_generic.lua#L8385-L8392) 检查英雄状态和调用间隔，满足条件才调用 `BotBuild.SkillsComplement()`。这段限频属于 OpenHyperAI。
2. [斧王的 SkillsComplement](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L151-L205) 通过 [J.GetProperTarget](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L335-L358) 优先读指定目标，没有时尝试攻击目标，并过滤友方英雄和建筑。随后依次评估 R、Q、W，前一项决定出手就返回。
3. 进入 Q 的分支后，[J.GetAroundEnemyHeroList](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/jmz_func.lua#L3764-L3770) 再按吼的范围查询敌人。[打断分支](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L224-L239)发现满足条件的施法者时返回高意愿。
4. [调用方](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L181-L190)准备动作队列并调用 `bot:ActionQueue_UseAbility(abilityQ)`。这是无目标施法。判断时关注的敌人不会作为参数传给吼。

还要分清技能数据和策略阈值。斧王脚本会在[读取半径后按天赋追加数值](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/BotLib/hero_axe.lua#L211-L218)。原始探针只覆盖技能等级 0 和 1。后续[动态元数据实验](03-metadata.md#dynamic)在构建 `27523821` 实测，四级吼叫学范围天赋后，技能的 `radius` 从 315 变为 385。按技能槽顺序找到的第七个天赋已学，其 `GetSpecialValueInt("value")` 返回 0。按这组原生读数，脚本中的加法会得到 385，无法据此断定它重复加成。实验没有加载 OpenHyperAI 的封装。Dota2Mind 直接用当前半径，`radius - 50` 属于策略预留距离。

同样，OpenHyperAI [改写的 GetHealth](https://github.com/forest0xia/dota2bot-OpenHyperAI/blob/cb814c6c8dc51ed08045d6efd9f4a48147992711/bots/FunLib/aba_global_overrides.lua#L408-L427) 在目标不可见时返回 666。先检查可见性，不能根据血量是否等于 666 反推可见性。真实血量也可能刚好是这个值。

<a id="adapter"></a>

## 3. Dota2Mind · Lua 只暴露两个操作

| 拟定操作 | 输入和输出 | 唯一职责 |
| --- | --- | --- |
| `observe(bot)` | 当前英雄 → 可序列化的观测 | 读取局面。保留视野、时间和查询范围，不提前删掉暂时打不了的敌人。 |
| `step(bot, intent)` | 当前英雄和最新意图 → 动作回执 | 用最新状态检查意图，每次最多提交一个新动作。紧急撤退可在同一回调先停止旧动作，再提交一次移动。下次回调核对结果。 |

每个英雄只维护一份执行进度。网络回调只保存响应，Rust 收到带来源和时间的观测后比较先手、等待和撤退。独立的 Dota2Mind 机器人直接调用原生 API，避免全局改写方法。意图和回执字段见 [02 通信协议](02-architecture.md#protocol)。

**谁可以发指令？** 同一套跳吼只由 `AbilityUsageThink()` 提交动作。装备和模式回调可以请求撤退，不能自行补发跳刀或覆盖施法。[三类回调实测](#blink)可以通过同一英雄对象共享计划。死亡重生、控制权切换后是否仍能读到旧状态尚未验证。切换时应作废旧计划。

### 调用前的最小检查

适配器把接口按调用对象登记。每个读数带来源、采样时刻、是否成功和失效原因。下面是项目的保守调用约定。具体方法和允许的对象仍以本构建的实测为准。

| 对象 | 允许依赖的证据 | 条件不满足时 |
| --- | --- | --- |
| 当前控制英雄 | 当前回调的 `GetBot()`、玩家、生命代次与控制权一致 | 停止提交，让新控制者重新观测 |
| 队友 | 只使用该接口允许读取的字段，执行能力以队友自己的新鲜上报为准 | 不跨英雄查询动作队列，不代发技能 |
| 可见敌人 | 有效句柄、可见、对应方法允许。只读本次需要的字段 | 立即停止读取后续字段，保留已知历史和失败原因 |
| 暂时消失的目标 | 最后观测时间、位置和当时的查询范围 | 交给 [08](08-world-state.md#identity) 降级为历史引用，不用旧句柄提交单位动作 |
| 技能、装备与天赋 | 当前内部名、等级、槽位和生效状态 | 变体切换后重新获取对象，缺失能力只禁用依赖它的行为 |

**两个容易漏掉的错误。** 共享模块的采样时钟要按当前英雄分开，否则同队第二人的采样会被第一人压掉。敌人即使可见也不能假定可调用 `IsIllusion()`。第四场旁观移除该查询后，相关警告降为零。[对照记录](experiments/shadow.md)还说明常规 `probe_ok` 未覆盖所有队友专用接口。

### 观测示例 · 把未知和空列表分开

下面只演示 `observe` 中的附近敌人查询。传入的 `bot` 是当前回调确认有效的己方英雄。`unit_id` 由 Lua 在本局内分配，输入是本次读到的单位句柄。

```lua
local function nearby_enemies(bot, unit_id)
    local units = bot:GetNearbyHeroes(1200, true, BOT_MODE_NONE)
    if type(units) ~= "table" then
        return nil, "query_unavailable"
    end

    local result = {}
    for _, u in ipairs(units) do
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
- **查询成功但结果为空。** 空表在 JSON 中明确编码为 `[]`。它只说明本次查询没有返回可见、存活的敌方英雄。不能据此判定周围安全。
- **候选顺序。** 用 `ipairs` 保留返回数组的次序，便于复盘。需要最近目标时，逐个复核可见性与当前距离，再从满足条件的候选中取最小值。不能直接取第一项。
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

**防止重复。** 先限定 `(match, team, session, bot, life)`，再用 `seq` 去重请求、用 `(plan_id, stage)` 去重动作。一次跳吼期间，更新同一计划的序号不能重置跳刀进度。若同一目标需要再次发起连招，分配新的计划编号。

**区分时限。** 新动作只能在当前意图有效时提交，有效期从请求发出算起。等待已发动作的证据使用独立的确认时限。即使意图已经过期，仍然要观察前一步的结果。首轮 150 ms 是实验参数，需测量落地后还有多少时间留给吼。

**回执按阶段记录。** `submitted` 表示已调用游戏接口，`observed` 表示看到了该步的效果，`cancelled` 表示该步在提交前取消，`interrupted` 表示有证据确认提交后被打断，`unknown` 表示提交后证据不足。例如第 185 次观测可以回传同一计划的两个结果。两条都关联 `source_seq=184` 和 `plan_id=42`，跳刀记 `observed`，吼因目标进雾记 `cancelled`。迟到的 `submitted` 不得覆盖已确认的结果。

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

两场脚本异常、跨单位调用和视野警告均为 0。另有 15 条引擎拒单。查 [04 的完整局](experiments/full-matches.md)可以看到同样的区别。通信、脚本健康和动作执行结果是三个独立指标。

<a id="radius"></a>

### 半径与排序 · 第一项一定最近吗？

**不能直接用第一项选最近的敌人。** 半径 1200 时，104 次查询能比较至少两个可见存活单位。其中 9 次按距离读数判断，排在最前面的可见单位更远。

另起一场限时测试（`smoke-WRUr7s9S`），沿用上面的游戏构建、阵容和 OpenHyperAI 版本。请求 32×，实测 4.64×。前两场 929 次采样对编号做过排序，所以单独统计本场。在同一个技能回调内，连续用保存的原函数查 1200、1599、1600，按返回次序记录可见存活单位的 `GetUnitToUnitDistance`。每行样本包含三次查询。

| 请求半径 | 返回表的次数 | 至少两个可测目标 | 首个可测目标并非最近 | 至少一个距离读数超出半径 |
| ---: | ---: | ---: | ---: | ---: |
| 1200 | 460 / 460 | 104 | 9 | 14 |
| 1599 | 460 / 460 | 150 | 11 | 7 |
| 1600 | 460 / 460 | 150 | 11 | 7 |

每列按查询次数统计，空表也计入返回表。1599 和 1600 的 460 组记录逐组相同，1200 和 1599 有 73 组不同。未刻意把目标固定在 1599 到 1600 之间，无法区分引擎是否截断了半径。本场回显 460 / 460，脚本异常、跨单位调用和视野警告均为 0，另有 9 条引擎拒单。

**三条可以复查的记录**

- 游戏第 30 秒，0 号玩家查询 1200 得到空表，紧接着查询 1599 却读到 6 号距离 1139.23、8 号距离 1251.60。
- 游戏第 70 秒，斧王查询 1200，第一项 8 号距离 997.28，第二项 6 号距离 971.61。按这个读数，第二项更近。
- 第 396.10 秒，5 号玩家查询 1200，返回的 3 号距离读数为 12960.16。对照 `MIND_TICK`，观察者上次采样在 25.17 个游戏秒前，坐标从 `[-5399, 4904]` 变到 `[6800, 5688]`。应单独复测重生和传送后的首次查询。

**如何使用这个结果。** 查询只用于收集候选。跳刀落地后，重新确认敌人可见、仍存活、距离满足吼的范围，再决定是否出手。下面用[独立的原生查询](#native-check)检查这些差异是否依赖 OpenHyperAI。

<details>
<summary>复现半径对照（只改临时副本）</summary>

在 Linux 项目根目录执行以下命令。保留原来的 `DOTA2_HOME`，确保它是绝对路径。运行时仍由原脚本创建隔离的对局目录。

```bash
trial=$(mktemp -d)
git archive 3e65f2f scripts/linux | tar -x -C "$trial"
```

在 `$trial/scripts/linux/probe/api.lua` 的 `sampleAPI` 中，紧接 `local id = self:GetPlayerID()` 加入以下代码。沿用当前函数的 `rawNearby`、`record` 和 `seq`。

```lua
local function measured(radius)
    local ok, list = pcall(rawNearby, self, radius, true, BOT_MODE_NONE)
    if not ok then return "error" end
    if type(list) ~= "table" then return "nil" end
    local ret = {}
    for i, u in ipairs(list) do
        if not u or u:IsNull() then ret[i] = "null"
        elseif not u:CanBeSeen() then ret[i] = "hidden"
        elseif not u:IsAlive() then ret[i] = "dead"
        else
            ret[i] = string.format("%d:%.4f", u:GetPlayerID(), GetUnitToUnitDistance(self, u))
        end
    end
    return #ret == 0 and "-" or table.concat(ret, ",")
end
local a = measured(1200)
local b = measured(1599)
local c = measured(1600)
record(string.format("MIND_RANGE %d %d %s %s %s", id, seq, a, b, c))
```

运行 `bash "$trial/scripts/linux/smoke.sh" --api --timescale 32`。从输出的 `run=` 目录读取 `stdout.log`。只统计进入 `DOTA_GAMERULES_STATE_GAME_IN_PROGRESS` 后的 `MIND_RANGE` 行，按玩家和序号关联 `MIND_API`。后三列依次对应 1200、1599、1600。`-` 表示空表，`玩家编号:距离` 保留查询次序，比较距离时跳过无效、不可见和死亡单位。

</details>

<a id="native-check"></a>

### 不加载 OpenHyperAI，第一项还会更远吗？

**会。** 即使移除 OpenHyperAI，也能观察到第一项更远、结果超出请求半径。两种现象都不需要 OpenHyperAI 的同名改写就能出现。不能据此定位引擎内部的原因。

仍用构建 `27523821` 和相同的十人阵容。逐文件核对 `game/` 与游戏安装目录一致。`bots/` 只放[固定选人](../scripts/linux/probe/native/hero_selection.lua)和[采样回调](../scripts/linux/probe/native/ability_item_usage_generic.lua)，不加载第三方模块。用 `BuybackUsageThink` 采样会接管默认买活，所以这里只比较接口读数。每场限时 135 秒，非完整对局。

每名存活英雄约每个游戏秒采样一次，死亡后第一次存活时立即取样。奇数序号依次查 1200、1599、1600，偶数反向查询，最后均重查一次 1200。每个可见存活目标既记录接口距离，也用双方坐标计算平面距离。表内为**首次查询 1200 的次数**，倍速为启动参数。

| 请求倍速和运行目录 | 全部采样 | 至少一个可测目标 | 至少两个可测目标 | 第一个可测目标更远 | 至少一个目标超距 | 死后首次存活时超距 / 该类采样 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 32× `smoke-ZIdCzEeK` | 8691 | 3838 | 1649 | 61 | 50 | 3 / 13 |
| 16× `smoke-ZZt4OHIr` | 8959 | 3530 | 1446 | 68 | 97 | 2 / 9 |
| 4× `smoke-hwEgzrOn` | 3534 | 1949 | 904 | 59 | 37 | 1 / 2 |
| 合计 | 21184 | 9317 | 3999 | 188 | 184 | 6 / 24 |

**如何读这张表。** 3999 次能比较多个目标，其中 188 次（4.70%）首个可测目标更远。9317 次至少有一个可测目标，其中 184 次（1.97%）出现超距。两列可以重叠。死后首次存活的样本仅 24 次。三场均未发现脚本异常、跨单位和视野警告，另有 29 条引擎拒单。

- **测距。** 三种半径下，接口距离和坐标平面距离均未发现差值大于 0.01 的记录。两种算法分别统计的超距和首项更远次数一致。
- **顺序。** 正序和反序查询都出现过超距与首项更远。同一回调重查 1200 的 21184 组结果全部相同。1599 和 1600 的结果有 7 组不同。不能假设两者等价。
- **位置变化。** 排除死后首次存活的样本，比较同一观察者相隔不超过 1.05 个游戏秒的相邻记录。观察者坐标变化时，7905 次有可测目标，其中 163 次超距。观察者坐标和完整 1200 结果均未变时，269 次有可测目标，未发现超距。这只是按读数分组，不能证明两次采样之间一直静止，也不能证明移动是唯一原因。

**查日志时先看三个例子。** 以下均来自 4×，单位距离取自当次采样。

| 游戏秒 | 观察者 | 读到了什么 |
| ---: | --- | --- |
| 17.000 | 0 号敌法师 | 一秒内从 `[-782, 52]` 附近移动到 `[4731, -6201]` 附近。1200 查询依次返回距离 8140、7820 的两人。同回调重查结果相同，下一秒空表。未记录位移原因。 |
| 187.000 | 4 号暗影萨满 | 本次先查 1600，返回 5 号，测得 1599.4441。随后查 1599 得到空表。相邻采样的坐标有变化，不能用这条数据定义精确边界。 |
| 206.433 | 5 号 Kez | 在观察到死亡后的第一个存活回调，查询 1200 却读到距离 9752 的敌人。约一秒后的样本为空。 |

**决策规则。** 同帧重查无法保证刷新结果。复活或大幅位移后，取消旧位置上的未提交步骤，按新位置复核候选。做范围判断时使用当下距离，做最近选择时遍历符合条件的单位。查询为空不能证明安全，查询非空也不能证明能打到。不会因某个候选超距而删除本轮其他有效目标。

复现命令和日志字段见 [Linux 运行说明](../scripts/linux/README.md)。[统计脚本](../scripts/linux/probe/native_report.py)可以直接复查原始日志。原生组和 OpenHyperAI 组的回调频率、策略和游戏进度不同，不能用两组比例评价哪套机器人更好。

<a id="actions"></a>

### 动作与取消 · 为什么走到撤退点还会吼？

**改目的地不会自动取消排队的技能。** 16× 测试中，斧王在第 255.933 秒收到普通撤退指令。第 258.367 秒已到撤退点附近，第 259.300 秒却在那里放出了旧计划的吼。若决定中断这套连招，先让旧计划失效，调用一次 `Action_ClearActions(true)`，再在同一回调发出撤退移动。

**测试条件。** 构建 `27523821`，不加载 OpenHyperAI。将[测试脚本](../scripts/linux/probe/actions.lua)作为 `bot_generic.lua` 完全接管，只给 2 号斧王下令。每个场景开始前回泉补给，回到起点附近并确认空闲、队列为空、一级吼可用。每场 19 个场景，三场共 57 次均符合[验收条件](../scripts/linux/probe/actions_report.py)。启动参数和日志目录分别为 8× `smoke-7b8qftfQ`、16× `smoke-5egwcadt`、32× `smoke-4dBdvIAk`。首次探索只跑了部分场景，不计入此表。

#### 移动中的六种处理

从起点向 A 移动，排队等待 0.6 游戏秒，再攻击移动到 B。约 0.4 游戏秒后，趁英雄还在前往 A 的路上，试着改去撤退点 C 或清队列。下表按实际进入目标点 110 范围的先后顺序记录路线。攻击移动只验证路径，未验证普攻命中。

| 中途操作 | 同一回调操作后的队列 | 实际路线 |
| --- | --- | --- |
| 不干预 | 等待、攻击移动 | A → B |
| `Action_MoveToLocation(C)` | 等待、攻击移动 | C → B，旧队列继续 |
| `ActionPush_MoveToLocation(C)` | 移动、移动、等待、攻击移动 | C → A → B，恢复原移动 |
| `ActionQueue_MoveToLocation(C)` | 等待、攻击移动、移动 | A → B → C |
| `Action_ClearActions(false)` | 空 | 继续到 A |
| `Action_ClearActions(true)` | 空 | 在干预点附近停下 |

清队列的两行，`GetCurrentActionType()` 都立即报告空闲。只有对照后续位置，才能区分继续移动和真正停下。动作切换时队列还可能短暂包含当前动作。不要靠队列长度统计实际执行次数。

#### 吼在不同阶段能否取消

把攻击移动换成排队的吼，测试技能仍在等待的情形。另从静止状态直接施放吼，在第一次看到 `q:IsInAbilityPhase()` 时干预。前摇指英雄已经开始做施法动作、技能尚未生效的阶段。

| 干预 | 吼还在排队 | 吼刚进入前摇 |
| --- | --- | --- |
| 不干预 | 到 A 后吼 | 原地吼 |
| 普通移动到 C | 到 C 后吼 | 原地吼，再到 C |
| Push 或 Queue 移动到 C | 未测 | 两种都原地吼，再到 C |
| 清队列，参数为 `false` | 继续到 A，未吼 | 原地吼 |
| 清队列，参数为 `true` | 停下，未吼 | 前摇中断，未吼 |
| 先用 `true` 停止，再普通移动到 C | 到 C，未吼 | 到 C，未吼 |

**何时已经太晚？** 单独等到吼进入冷却再停止，冷却和自身护甲效果均保留。这里用前摇、冷却和自身护甲效果共同确认吼已放出。只有前摇、队列为空或魔法值变化都不足以证明成功。没有敌人参与这组测试，无法判断嘲讽命中。持续施法、可立即释放的技能和其他英雄仍要单独验证。

**接入 `step` 时的约定。** 先按计划编号作废尚未提交的后续步骤，拒绝迟到的旧响应。确认允许打断当前动作后，才执行一次停止和撤退。接下来的回调核对位置、前摇、冷却和效果。已经提交的吼若被打断，保留提交记录并注明中断证据，不能改写成提交前取消。没有明确证据时保留 `unknown`，不自动补放。

复现用 `bash scripts/linux/smoke.sh --actions --timescale 16`。详见 [Linux 运行说明](../scripts/linux/README.md)。这组实验由同一个 `Think()` 发令。下一组改用三个真实回调。

<a id="blink"></a>

### 跳吼与撤退 · 清完队列，旧计划还会回来吗？

**会。** 清队列只能处理已经提交的动作。另一个回调仍然可以重新提交旧指令。在本次对照里，斧王已经开始撤退，物品回调又补发了一次吼。三次都命中了狼人，三次都没撤走。拦住这条旧指令后，斧王三次都回到了起点。

**怎么测。** 构建 `27523821`，不加载 OpenHyperAI。[服务器脚本](../scripts/linux/probe/blink_setup.lua)只在开局给 2 号斧王发一把跳刀，把他和 6 号狼人放在河道。斧王从己方可见单位中辨认狼人。每个场景观察 6 个游戏秒，等待技能和物品恢复后再开始下一项。回调、位移、施法、嘲讽都由游戏实际执行，重复和迟到请求由[测试脚本](../scripts/linux/probe/blink/blink_trial.lua)在 Lua 中构造。为了切中指定阶段，跳前与落地撤退场景会等待模式回调提出取消。

| 场景 | 干预时机 | 三轮共同结果 |
| --- | --- | --- |
| `before` | 模式回调在跳刀提交前取消 | 未跳、未吼，走向后方撤退点 |
| `landed` | 模式回调在落地后、吼提交前取消 | 已跳、未吼，回到起点 |
| `windup` | 物品回调在吼的前摇中取消 | 前摇中断，吼未进冷却，狼人未被嘲讽，回到起点 |
| `hit` | 正常跳吼，同时尝试重复跳刀和模式移动 | 重复与冲突请求被拒，吼命中狼人 |
| `late` | 物品回调在吼生效后才取消 | 已经命中，撤退保留原有技能效果 |
| `unsafe` | 与 `landed` 相同，但故意绕过检查补发旧吼 | 旧吼命中，斧王留在落点。验收要求复现这个错误 |

**如何确认命中。** 跳刀要看到超过 500 的实际位移和物品冷却。吼要看到前摇、冷却、自身护甲效果，以及可见狼人的 `modifier_axe_berserkers_call`。例如 16× 的 `hit` 在游戏第 38.767 秒确认落地，38.800 秒提交吼，39.133 秒读到嘲讽。撤退则核对结束坐标和队列。只看到清队列调用不能算撤退成功。

**落地后还要等附近列表吗？** 15 次落地时，已知可见目标距离均为 58，一级吼半径为 315，但有 12 次 `GetNearbyHeroes(315, true, BOT_MODE_NONE)` 当下没有返回狼人。下表时间从确认落地算到首次在附近列表看到狼人，使用游戏秒。它是采样观察值，不能用来设定固定等待时长。

| 请求倍速与日志目录 | 落地即查到 | 首次查到的间隔 |
| --- | ---: | ---: |
| 8× `smoke-nCmlC7Wp` | 0 / 5 | 0.133–0.234 秒 |
| 16× `smoke-yt4fCQYa` | 0 / 5 | 0.200–0.300 秒 |
| 32× `smoke-nOVr30I0` | 3 / 5 | 0–0.100 秒 |

**执行约定**

1. 计划号、已提交的阶段和撤退标记放在同一英雄对象上。提交前依次检查计划号、取消状态、阶段是否重复和调用者权限。在调用游戏接口之前标记该阶段已提交。
2. 跳刀落地后，从 `GetUnitList(UNIT_LIST_ENEMY_HEROES)` 重新找仍可见、存活且身份明确的目标，用当前距离和技能半径决定是否出手。附近列表暂时漏人时无需固定等待。目标进雾或身份不清时，不沿用旧位置施法。
3. 撤退请求优先。先作废计划，再由技能回调调用 `Action_ClearActions(true)` 和一次移动。阻止旧计划重发，同时继续观察已提交技能的结果。三轮共拦截 15 次重复跳刀、15 次上一计划的重放、12 次撤退后的旧吼和 14 次模式移动。

**排查记录。** 初测起点与实际寻路终点偏离约 155，改用可达点。另一次狼人离开视野后，等待下一场景超时，随后调整双方站位并缩小狼人的归位范围。对敌方狼人调用 `IsIllusion()` 还触发了 `not a teammate` 警告。已去除这项敌方查询，并让[验收脚本](../scripts/linux/probe/blink_report.py)拒绝带此警告的日志。上表只统计修正后的三轮。当前固定阵容里只有一个狼人，未验证幻象识别。

复现用 `bash scripts/linux/smoke.sh --blink --timescale 16`。详见 [Linux 运行说明](../scripts/linux/README.md)。

<a id="decision"></a>

### Rust 返回进攻时，斧王还应该跳吗？

**先查计划有没有被撤销，再决定能否执行。** 在 16× 对照里，序号 4 的撤退先到，序号 3 的进攻在发出后约 99.80 ms 才被处理。旧进攻仍在 150 ms 有效期内。只检查时间，英雄就可能在撤退时重新跳回去。

沿用上节的河道、跳刀和固定狼人，替换斧王的执行脚本。每局一个 [Rust 进程](../scripts/linux/probe/decision.rs)监听容器回环地址。[Lua](../scripts/linux/probe/decision.lua)上报真实目标距离、跳刀和吼的可用状态。危险标记由测试注入。Rust 遇到危险返回撤退，否则只在两项都可用、距离 600 到 1050 时返回进攻，其余返回等待。延迟和进程退出由测试安排，决策规则不读取场景编号。

| 场景 | 怎么验证 | 三轮结果 |
| --- | --- | --- |
| 重复请求 | 序号 1 的同一观测发两次，服务端两次都回应 | Lua 只接受一次，每局跳吼命中一次 |
| 超时 | 序号 2 的进攻额外延迟 350 ms | 本地先撤退，随后拒绝过期进攻 |
| 乱序 | 先发进攻观测 3，再发带危险标记的 4。只延迟 3 | 先执行 4 的撤退，再丢弃 3，全程未跳 |
| 已撤销计划 | 接受 5 后，起跳前为同一计划发出更新 6。落地即触发本地紧急撤退 | 已跳未吼，返回起点。即使 6 更新且未过期，仍拒绝进攻 |
| 断连 | Rust 收到 7 后在写响应前退出 | Lua 收到无有效正文的回调，直接撤退，不等超时 |
| 恢复 | 启动器等 0.4 秒重启一次 Rust。Lua 重新观察后发送 8 | 核对新进程和新计划，再次跳吼命中 |

构建 `27523821`，每轮 6 个场景。下表单位为**真实毫秒**，各列从对应请求发出计时。响应按 Lua 技能回调处理时刻统计，撤退按下达移动指令时刻统计。实际到达撤退点、技能冷却和狼人受嘲讽另由[验收脚本](../scripts/linux/probe/decision_report.py)核对。

| 请求倍速和运行目录 | 超时撤退 | 过期进攻 2 | 新撤退 4 / 旧进攻 3 | 已撤销的进攻 6 | 断连撤退 | 恢复后提交吼 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 8× `smoke-GFQ2goq6` | 166.36 | 399.72 | 10.17 / 79.40 | 100.03 | 22.59 | 40.03 |
| 16× `smoke-C3Ewx46U` | 161.54 | 361.44 | 33.21 / 99.80 | 81.66 | 11.45 | 18.89 |
| 32× `smoke-At6aYBrG` | 161.49 | 394.81 | 33.01 / 74.70 | 100.10 | 27.12 | 21.12 |

**执行规则**

1. HTTP 回调只收消息。技能回调核对版本、对局、阵营、英雄、序号、计划和目标。新观测取代旧观测，重复请求沿用第一次发送的时间，不能延长有效期。
2. 从发送起满 150 ms 就禁止按原意图提交新动作。超时撤退要等下一次技能回调，因此可能晚于 150 ms。明确的通信失败可以更早触发撤退。这三轮的数据不能作为延迟上限。
3. 落地后在本地复查距离、视野、控制状态、技能和期限，直接决定是否吼。撤退先作废整份计划，再停止并移动。服务恢复后只采用新观测，不补发旧动作。

复现用 `bash scripts/linux/smoke.sh --decision --timescale 16`。该模式为了制造乱序会同时发出两个请求。它只覆盖一名斧王和固定目标，未验证十名英雄持续并发决策、任意网络中断时长或自动评估危险。参见 [Linux 运行说明](../scripts/linux/README.md)。

### 通用适配器的验收顺序

[09](09-hero-strategy.md#arbitration) 负责行为优先级，适配器只验合法性与执行结果。先把下表的输入录成最小回放，再做真实对局。每条样本都要保留调用主体、请求时间、前后观测、所处阶段、结果与拒绝原因。

| 样本 | 预期结果 |
| --- | --- |
| 同一回调先遇到空技能对象，后遇到可用物品 | 跳过空对象，其他能力仍可评估，不产生 Lua 异常 |
| 查询失败、成功空表、视野中有敌人 | 三种输出可分别重放，前两种都不能证明安全 |
| 两名英雄同帧采样，回包倒序到达 | 各自只收自己的响应，不互相推进进度，不漏采第二名英雄 |
| 已提交的技能在前摇中被打断 | 保留提交事实。只有明确证据才标记中断，缺证据记未知 |
| 计划撤销、新生命代次开始或控制权交接 | 旧指令执行次数为零，迟到证据只进旧记录 |

### 尚未覆盖的场景

| 测试 | 检查点 |
| --- | --- |
| 视野与范围 | 让目标走出查询半径、进入迷雾、重新出现。分别记录本人和队友的观测，历史位置不得触发单位施法。 |
| 半径与刷新时机 | 控制静止目标停在 1599 与 1600 之间，比较查询边界。复活、传送后参照跳刀实验逐帧采样。 |
| 单位身份 | 两名队友同时看到同一目标，再加入同名幻象。核对真身能否对齐、不同单位是否被错误合并。死亡重生后重新验证映射。 |
| 动作队列 | 在持续施法、目标失效和跳刀已提交但还没落地时重复取消实验。 |
| 回调与抢占 | 已验证[十人并发上报](02-architecture.md#bridge)和[双人执行与撤销](02-architecture.md#duo)。下一步验证跨计划重放、死亡重生和控制权切换。 |
| 结果不明 | 让施法被打断、目标离开范围或斩杀后冷却重置。检查“提交、施法、命中”是否能分开解释。 |
| 本机通信 | 延长服务中断，验证连续超时、限频重连、回执丢失与重传、错误目标和跨局响应。 |
