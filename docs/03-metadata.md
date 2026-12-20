# 03 · 游戏元数据与版本更新

[返回设计索引](design.md) · [定时任务](../.github/workflows/metadata.yml) · [检查记录](https://github.com/FlowLLM-AI/Dota2Mind/actions/workflows/metadata.yml)

**只用 Valve 官方数据驱动更新。** 官网负责发现变化，Linux 对战机安装的游戏文件提供对应版本的配置，真实对局验证机制。局内血蓝、可见性、技能是否可用等由 [Lua 观测](01-bot-api.md)提供。社区项目仅供研究。

[单英雄模式](experiments/axe.md)直接读取当前安装的 `items.txt`。开局前用[配方校验器](../scripts/metadata/axe_shop.py)核对护腕、相位鞋和刃甲的组件与卷轴，生成购买顺序。物品表摘要和构建写入本局 `shop.json`。这项检查针对本地版本，官网定时检查覆盖的字段见下表。

## 发现变化后，先分析，再提 Issue

[GitHub Actions](../.github/workflows/metadata.yml) 每 6 小时检查一次，计划时间为北京时间 02:17、08:17、14:17、20:17。可在默认分支手动运行。检查只使用公开接口，无需 Steam 账号、服务器 SSH 或第三方数据服务。

| 监测对象 | 比较方式 | 需要关注的影响 |
| --- | --- | --- |
| [Valve 客户端版本](https://api.steampowered.com/IGCVersion_570/GetClientVersion/v1/) 与补丁列表 | 分别比较 `active_version` 与最新补丁号 | 补丁号相同也可能发生客户端更新 |
| 英雄和物品列表 | 按 ID 和内部名排序，比较数量与 SHA-256 | 增删、改名、ID 变化。忽略翻译和列表顺序 |
| 斧王的狂战士之吼、淘汰之刃，祸乱之源的蚀脑，闪烁匕首 | 比较[监测基线](../scripts/metadata/baseline.json)中的逐级数值，独立于版本号 | 跳吼落点、控制时间、斩杀阈值、队友跟进窗口 |

[检查脚本](../scripts/metadata/check.py)按字段关联策略和场景。例如 `item_blink.blink_range` 发生变化，报告会列出旧值、新值，并推荐复测跳刀落点和双人时机。实际胜率或策略收益需要实验。**监测范围有限**，单独变化的其他英雄技能、引擎机制、未改变监测信号的 Steam 构建都可能漏报。索引摘要只能提示映射有变，需在本地对照完整配置定位具体条目。

| 结果 | 自动处理 |
| --- | --- |
| 与基线一致 | 只写 Actions 摘要 |
| 有差异且第二次读取一致 | [通知脚本](../scripts/metadata/notify.py)创建或更新一条机器人 Issue。相同报告不重复发送，手动关闭后相同内容不重开 |
| 网络重试失败、必填字段缺失、两次结果不一致 | 任务失败，不修改 Issue 和基线 |

Issue 正文由机器人维护。验证记录写在评论里。工作流没有代码写权限，不会改策略、部署游戏或自动提 PR。

## Linux 验证后再提 PR

1. **对齐版本。** 在新一批对局前，分别记录 Steam `appmanifest_570.acf` 的 `buildid`、`steam.inf` 的 `ClientVersion` 和官网补丁号。三者含义不同。即使官网检查没有变化，本机构建变化也要比较 VPK。保留原快照。
2. **核对受影响的字段。** 从新构建提取配置，对照官网和局内读数。缺失值记为未知，避免按零值计算。官网先于服务器更新时，保留 Issue 等待版本一致。
3. **复测。** 在[隔离对局](../scripts/linux/README.md)按影响选择 `--blink`、`--duo`、`--tactics` 等场景。没有对应场景的机制需补充实验。验证失败时保留差异与日志。
4. **提交 PR。** 附上构建号、差异和验证记录，审查候选基线后更新仓库，用 `Closes #编号` 关联 Issue。仅新对局切换快照。历史对局保留原始数据、解析器版本、校验值与策略提交，按版本评估胜率。

在仓库根目录执行以下命令。候选文件单独保存，避免请求失败时覆盖基线。

```bash
python3 -B scripts/metadata/test_check.py
python3 -B scripts/metadata/check.py
candidate=$(mktemp)
python3 -B scripts/metadata/check.py --snapshot > "$candidate" &&
  diff -u scripts/metadata/baseline.json "$candidate"
```

## 在对战机生成静态快照

[提取脚本](../scripts/metadata/snapshot.py)读取已安装的官方客户端，找到 `pak01_dir.vpk` 下的全部 `scripts/npc/` 文件。每个文件合并预加载部分和分卷数据后校验 CRC。提取前后检查安装状态、Steam 构建和客户端版本。新快照先写临时目录，完成后再改名。同名快照逐文件比对，发现损坏就报错，保留现场。

| 文件 | 用途 |
| --- | --- |
| `raw/` | 保留 NPC 文件原始字节，便于追溯字段、查看非数值配置和重新解析 |
| `manifest.json` | 格式版本、构建号、客户端版本、逐文件 SHA-256、英雄和物品索引摘要、冲突与跳过项 |
| `numbers.tsv` | 每行依次为类别、内部名、字段、数值序列。首行记录格式版本、构建、客户端、行数和正文摘要 |

数据留在对战机，Git 只管理工具、监测基线和验证记录。仓库根目录运行以下命令，`DOTA2_HOME` 与现有 Linux 启动脚本共用。示例使用 Python 3.12 和 Rust 2021 edition，均只依赖标准库。

```bash
p=scripts/metadata
python3 -B "$p/snapshot.py" "$DOTA2_HOME/game" "$DOTA2_HOME/metadata"
# 使用上一条命令输出的目录。以下为实测快照。
snap="$DOTA2_HOME/metadata/27523821-347c2a080616d56b"
python3 -B "$p/verify.py" "$snap"
```

[校验脚本](../scripts/metadata/verify.py)检查目录标识、原始文件与数值表的摘要，再对比仓库里的官网基线。对比新版本时可用 `--baseline "$candidate"` 指定本次候选基线，用 `--previous "$old"` 传入旧快照，输出原文件变更和数值字段的新增、删除及修改。旧版本复核应使用当时的基线。基线与客户端不符时返回失败，两个版本的对照只用于排查。

### Rust 怎样查询

[读取模块](../scripts/metadata/metadata.rs)在开局前解析一次已校验的数值表，要求 Steam 构建号与对局一致。Rust 检查表头、字段数量、重复行和数值合法性。SHA-256 校验由上一步负责。查询时仅访问内存。

```rust
let db = Metadata::parse(&text, build)?;
let damage = db.at_level("ability", "axe_culling_blade", "damage", 2);
let radius = db.at_level("ability", "axe_berserkers_call", "radius", 4);
let cooldowns = db.values("ability", "bane_brain_sap", "AbilityCooldown");
```

- `values` 返回完整序列。只有确认某个字段按等级排列时才用 `at_level`。等级从 1 开始，等级 0 和数组越界返回 `None`。单值视为常量，调用方负责检查技能实际等级上限。显式零保留为 `Some(0.0)`。
- 提取顶层数值和 `AbilityValues` 中直接声明的数值或 `value`。例如吼叫半径 315 与天赋加成分开处理。动态表达式、继承默认值、命石、神杖和天赋等条件效果不自动展开。对局里的当前有效数值优先。
- 同一个键存在不同数值时，候选值写入清单，查询返回未知。定义条目数量包含模板、天赋和通用技能。没有显式数值的定义只存原文。

可用[命令行示例](../scripts/metadata/query.rs)单独验证查询。传入的构建号应来自当前对局或安装清单。

```bash
tmp=$(mktemp -d)
compiler="${RUSTC:-$DOTA2_HOME/runtime/rust/bin/rustc}"
"$compiler" --edition=2021 -O "$p/query.rs" -o "$tmp/query"
"$tmp/query" "$snap/numbers.tsv" 27523821 ability axe_culling_blade damage 2
python3 -B -m unittest discover -s "$p"
"$compiler" --edition=2021 --test "$p/metadata.rs" -o "$tmp/tests" && "$tmp/tests"
```

### 构建 27523821 实测

[英雄标签导出与核对](12-scenarios.md#sources)复用本地快照及官网英雄 ID 目录。静态 `Rolelevels` 表示标签强度，不能作为经济位置或当前可施放能力。

连续提取两次，快照标识均为 `27523821-347c2a080616d56b`。151 个原始文件和派生数据共占约 11 MiB，数值表约 1.6 MiB。两次对比无差异。

| 类别 | 唯一内部名 | 有可查询数值的内部名 | 数值字段 |
| --- | ---: | ---: | ---: |
| 英雄（含基础模板和假人） | 130 | 130 | 3,765 |
| 技能（含天赋等） | 1,996 | 1,788 | 13,158 |
| 物品（含配方等） | 566 | 566 | 5,190 |
| 单位 | 359 | 358 | 8,120 |
| 合计 | 3,051 | 2,842 | 30,233 |

**官网交叉核对。** 128 个英雄和 566 个物品的 ID、内部名与官网基线一致。25 个监测字段中 24 个数值相同。另一个是斧王狂战士之吼的施法距离。官网显示 0，配置声明无需目标且未指定距离。只有明确为无目标、没有点或单位目标标志、未定义施法距离且官网值为 `[0]` 时，才单列为不适用。该值不会作为零写入快照。

**异常记录。** 7 个冲突字段涉及兽王召唤物技能、干扰者技能、卓尔游侠、物品 `item_angels_demise` 和巫妖冰柱。米波的 `AbilityDefinitions` 下还有两个直接写入的属性 `AbilityCastPoint` 和 `AbilityCastAnimation`，保留原文并跳过，避免误当成两个技能。具体键和值见清单。

<a id="scoring"></a>

## 斧王与祸乱之源怎样使用快照

[对战启动器](../scripts/linux/smoke.sh)为 `--tactics`、`--compare`、`--motion` 和 `--adaptive` 选择[当前评分实验校准过的快照](../scripts/linux/probe/facts.rs)。目录缺失时，从本机 VPK 生成一次。启动前核对安装状态、构建、客户端、文件摘要和官网基线。即使新快照属于同一个构建，也须重新核对摘要才能接入。GitHub 定时任务不会触发游戏更新或改动运行中的评分器。

**每局只在启动时读表。** 对局目录保存 `numbers.tsv`，Rust 校验包含表头的完整文件 SHA-256，取出本实验用的四个数值。开局前生成 `vscripts/bots/facts.lua`，其中记录快照标识、版本、表正文摘要和参数。进入对局后 Rust 只在内存里算分，Lua 仍负责最后一次施法检查。

| 数据 | 这版怎样使用 | 保留的实验条件 |
| --- | --- | --- |
| 一级蚀脑伤害 90 | V1 记录预期伤害，V2 每个可命中样本计一次，V3 按命中数和伤害计算净收益 | V1 仍按成功或失败记分。V3 的 2 和 6 是统一分母的换算系数 |
| 一级吼叫持续 2,100 ms | V1 取基础时长与 2,000 ms 保守估计中的较小值 | V2、V3 使用实测控制时长。前摇、转身和回包合计用时不能从基础配置推导 |
| 吼叫半径 315 | 记录为快照基准，落地后用 Lua 实测半径判定 | 蚀脑的施法距离同样由局内 `GetCastRange()` 提供 |
| 跳刀距离 1,200 | Lua 在请求和执行两处，把跳跃上限限制在物品范围内 | 测试只尝试 600～1,050 的跳跃，保留原场景的安全余量 |

本实验要求两项技能均为一级。对照报告保留独立的实测预期，例如服务端应记录 90 点蚀脑伤害。复测时使用当前项目编译的评分器重新读取当局数值表，重新生成 Lua 参数并逐字节对比。配对报告也检查两份文件是否相同。旧记录没有这两份文件，只能用对应构建的校准快照复算，不能补证当年读取过哪些文件。详见[运行与回放](../scripts/linux/README.md#tactics)。

### 接入前后的回归记录

构建 `27523821`，快照 `27523821-347c2a080616d56b`。在两档请求倍速下，各运行一次三轮固定场景和一对七轮移动目标场景。下表的净值为控制期内蚀脑伤害减去斧王总承伤，单位为生命值。

| 请求倍速 | 固定场景 | V2 运行目录和净值 | V3 运行目录和净值 |
| --- | --- | --- | --- |
| 8× | `smoke-8uMIoLNF` | `smoke-mamA0wNo`，270 − 252 = +18 | `smoke-mH6cLXwz`，450 − 485 = −35 |
| 4× | `smoke-Kop0hgLo` | `smoke-8Ku36hJJ`，270 − 314 = −44 | `smoke-8ejpOOQu`，450 − 482 = −32 |

固定场景共 66 次请求全部配对，8 次评分均可复算。两次都按预期立即跳、等待后跳、撤退。移动场景中 V3 每组多命中两次，同时承担更多伤害。两组净值差方向相反，不能据此判断倍速影响或策略强弱。

另外用 8× 运行两套对照，覆盖另外两种启动方式。

- `--compare` 的立即跳、等待、撤退各五轮，依次为 `smoke-lUmzTRbk`、`smoke-AXdKbUjF`、`smoke-ND1w3EHL`。第五轮蚀脑剩余冷却 1.85 秒，目标约 1.1 秒后尝试离开。V1 建议等，实际立即跳打出 90 点、斧王承伤 52 点，等待组两项均为零。复现了[旧版时机误判](02-architecture.md#compare)。
- `--motion` 的 V1 和 V2 各六轮，依次为 `smoke-Ui2zU7C0`、`smoke-SEKCuERc`，两版均在控制期内打出 270 点。

**交叉回放。** 接入前的 `b7f0775` 和新程序分别复核本轮 11 场、[两场旧固定场景](02-architecture.md#tactics)和[四对旧移动场景](02-architecture.md#adaptive)。21 场共 123 轮的评分与动作均通过日志复核，两个版本输出的报告一致。另用测试数据将伤害从 90 调到 88，静止且已就绪的 V3 样例从跳入改为撤退，验证评分确实使用了输入值。修改测试副本的数值表或 Lua 参数时，校验会拒绝该副本。

**当前边界。** 这里的评分器只覆盖上述双英雄组合。后来 [07 的完整局旁观](experiments/shadow.md)也读取校验后的快照，单独对照当前技能读数和 OpenHyperAI 的估值。该接入没有改写 OpenHyperAI 的技能表。地图、引擎内部机制和未测的天赋装备组合仍要独立验证。

<a id="dynamic"></a>

## 动态元数据 · 如何知道一个加成是否已经生效

**每个字段分别验证。** 同一个蚀脑技能，天赋加成可以直接读到，以太之镜和玲珑心的效果则需额外计算。当前规则只覆盖下表中的技能与装备组合。静态快照用于查询同等级的基础值和校验装备参数。缺少必要的局内读数时，Rust 对该字段返回未知，避免把基础值当作有效值。

| 字段 | Bot API 读数 | 当前构建的处理方式 |
| --- | --- | --- |
| 吼叫半径 | `GetSpecialValueInt("radius")` 在学天赋前后为 315、385 | 直接取当前值，不能再加 70 |
| 控制时长 | `GetSpecialValueFloat("duration")` 一级约 2.1 秒，四级 3 秒 | 对照服务器嘲讽开始和结束的时刻，容许 60 毫秒采样误差 |
| 蚀脑伤害 | `GetSpecialValueInt("brain_sap_damage")` 一级 90，四级 300，四级有伤害天赋 575 | 天赋已计入。用狼人实际受伤事件核对，此处不推算其他目标的减伤 |
| 蚀脑施法距离 | `GetCastRange()` 从 625 变为 750，带以太之镜仍为 750 | 距离天赋已计入。对本次主栏生效的以太之镜，加一次 `cast_range_bonus` 的 200，得到 950 |
| 蚀脑冷却 | `GetCooldown()` 四级为 11 秒，获得魔晶后为 7 秒 | 魔晶已计入。持玲珑心时只乘一次 `1 − 20%`，分别为 8.8 和 5.6 秒。施法以后直接使用 `GetCooldownTimeRemaining()`，不再打折 |

### 如何验证

[服务器脚本](../scripts/linux/probe/dynamic_setup.lua)在隔离局中把英雄升到 25 级，单独设置技能等级和天赋，分轮添加以太之镜、玲珑心、魔晶和神杖，最后移除镜子和玲珑心。[Bot Lua](../scripts/linux/probe/dynamic.lua)只读己方技能、主栏物品和可见目标，先向[本局 Rust 进程](../scripts/linux/probe/dynamic.rs)请求估计，再按既定场景施法。Rust 用轮号检查消息顺序，计算函数只接收英雄角色、技能等级、技能读数和装备加成。它看不到测试站位、命中结果和将来的装备顺序。

[回放报告](../scripts/linux/probe/dynamic_report.py)从原始 Bot 采样重算结果，逐项对照实时回执，再独立核对服务器的伤害、控制、位移与冷却记录。观察距离时刻意下达超距施法指令，测量英雄要先走多远。只看最终有没有命中会把自动走近误判成射程增加。运行命令和日志路径见[Linux 操作说明](../scripts/linux/README.md#dynamic)。

### 构建 27523821 实测结果

使用快照 `27523821-347c2a080616d56b`。请求 8× 的 `smoke-rGlXLEqa`、16× 的 `smoke-irhq9d8i` 各完成 12 轮，每轮两名机器人各发一次请求。48 个施法前回执与离线重算一致。两场的结果如下。

| 对照 | 实际结果 | 对策略的含义 |
| --- | --- | --- |
| 斧王四级吼叫，狼人距离 350 | 未学范围天赋时没有嘲讽，学习后命中，距离 430 时再次落空 | 以当前的 385 判断范围。第七个天赋 `special_bonus_unique_axe_2` 已学，单独读取它的 `value` 返回 0 |
| 蚀脑距离天赋已学，狼人距离 850 | 无镜时先移动 101.7，带镜后原地施法。移除镜子后又移动 101.7 | 只用技能接口读到的 750 会低估带镜时的射程 |
| 以太之镜在主栏，狼人与祸乱之源相距 940 / 980 | 前者原地施法，后者先移动 30.5 | 这两个边界样本与预测距离 950 一致 |
| 四级蚀脑依次获得玲珑心、魔晶、神杖，最后移除镜子和玲珑心 | 初始冷却依次为 11、8.8、5.6、5.6、7 秒。魔晶使 `shard_radius` 读数从 0 变为 550 | 神杖在这组条件下没有继续改变蚀脑的伤害、射程与冷却。没有测试其他技能或次级目标 |

**适用范围。** 这是单独的 `--dynamic` 实验。等级由服务器设置，只验证技能一级和四级、固定天赋和主栏已生效的单件装备。测试没有覆盖背包切换后的禁用期、多个减冷却来源叠加、命石切换、目标抗性和保护效果。实时估计尚未替换 V1～V3 的一级校准条件，也不能直接当作完整 5v5 的通用结算公式。

## 从技能面板到实际扣血

[伤害结算与斩杀线](experiments/damage.md)单独记录护甲、魔抗、法术增强、洞察烟斗、薄葬和淘汰之刃的对照。快照给出基础数值，目标的当前防御取自 Bot API。预测、服务器结算返回值、实际扣血和是否死亡分开记录。

<a id="contract"></a>

## 字段怎样进入决策

同一数值可能有四个版本。以斧王一级淘汰之刃为例，受测构建的官方快照为 275，完整对局里读取到 275，该版 OpenHyperAI 的基础估算为 250。实际扣血还取决于命中时目标剩余生命。四个值应分列，不能拿一次只扣了 64 血的斩杀去改写技能基础值。

| 读到的内容 | 可用范围 | 冲突与缺失处理 |
| --- | --- | --- |
| 官网补丁、英雄及物品索引 | 提醒、定位影响面 | 只更新差异报告，不能热切换对局配置 |
| 客户端快照 | 本构建的基础数值、等级向量、装备依赖 | 校验不符时拒绝使用。没有匹配安装时只保留可核验的历史回放 |
| 己方当前读数 | 本局、本单位、本时刻的有效值 | 已确认包含某项修正时不再叠加。未知变体不沿用旧对象 |
| 上游脚本估算 | 解释它为何做出选择 | 记录策略版本和公式，不作为官方字段的纠错源 |
| 服务器结算事件 | 赛后校验、建立回归样本 | 不得作为当时已知的生命、位置或保护状态 |

**拟议的消费约定。** 每项数值记录 `kind、name、field、level、unit、source、build、snapshot`，动态值再带观察者、采样时间和已包含的修正。字段的单位由消费者显式声明，例如秒转毫秒只做一次，百分数与比例不能混用。读数为零时先检查该字段能否合法为零。旁观脚本对两个已知伤害字段采用零值回退，不能推广到零耗蓝、无目标技能或合法的零冷却。

### 一次版本切换怎样验收

1. 先检查数据来源是否完整。构建号、客户端版本、官网补丁和仓库基线分别列出，不能用其中一项代替全部。写入新快照后核对摘要和字段数。
2. 对新增、删除、重命名、类型、等级数量、数值和单位变化分组。按消费端追溯到观测、计算、计划或回放。未建立依赖映射的变化列为未归类，不能自动认定无影响。
3. 斩杀阈值变化复测阈值前后各一点及薄葬。位移或施法距离变化复测射程内外和移动目标。技能时长变化复测队友早到、压线与晚到。物品变化复测仓库、背包、主栏和实际生效。
4. 在同一新构建上对照旧规则和候选规则。旧快照用于解释旧局，不能把不同补丁的自然胜率差直接归因于策略。未通过时保留原基线及失败日志，暂停依赖该变化的新批次。
5. 只在核验后更新基线、版本绑定和测试数据。回退时将客户端、快照与策略作为匹配集合恢复。若旧客户端不可得，保留回放并禁用受影响行为，不强行把旧快照装进新引擎。

## 原始元数据 · 客户端配置

从当前对战机的 `game/dota/pak01_dir.vpk` 索引读取 `scripts/npc/` 下的 Valve KeyValues 文件。实测 Steam 构建 `27523821`、客户端版本 `7045`，英雄目录中 130 个配置文件去掉 `base` 和 `target_dummy` 后，与官网 128 个英雄内部名逐一吻合。同期官网物品索引返回 566 条记录。

| 文件 | 提取内容 |
| --- | --- |
| `npc_heroes.txt`、`heroes/npc_dota_hero_axe.txt` | 从英雄索引跟随 `#base` 引入的分英雄文件，读取基础属性、技能槽、天赋和英雄专属技能数值。 |
| `npc_abilities.txt`、`npc_ability_ids.txt` | 补充通用技能定义和标识映射。英雄专属技能还需读取各英雄文件。 |
| `items.txt`、`neutral_items.txt` | 物品内部名、价格、配方、主动效果和中立物品配置。 |
| `npc_units.txt` | 小兵、野怪和建筑等单位的基础参数。当前血量和位置仍由局内观测提供。 |
| `bot_roles.txt`、`bot_builds.txt` | 可选的默认位置和出装参考。团队分工、购买顺序由策略决定。 |

## Valve 网站 Data Feed · JSON 查询

以下六个 GET 请求已核对返回结构。它们是 Dota 2 官网使用的数据接口，适合局外同步与交叉检查。客户端升级时重新校验字段。网络不可用时对局继续使用已固定的本地快照。

| 请求示例 | 返回路径 | 用途 |
| --- | --- | --- |
| [英雄列表](https://www.dota2.com/datafeed/herolist?language=schinese) | `result.data.heroes[]` | 查英雄 ID、内部名和中文名 |
| [英雄详情 · 斧王](https://www.dota2.com/datafeed/herodata?language=schinese&hero_id=2) | `result.data.heroes[0].abilities[]` | 按技能名查 `cooldowns`、`mana_costs`、`special_values` |
| [物品列表](https://www.dota2.com/datafeed/itemlist?language=schinese) | `result.data.itemabilities[]` | 查物品 ID 和内部名 |
| [物品详情 · 跳刀](https://www.dota2.com/datafeed/itemdata?language=schinese&item_id=1) | `result.data.items[0].special_values[]` | 按参数名查距离等数值 |
| [补丁列表](https://www.dota2.com/datafeed/patchnoteslist?language=english) | `patches[]` | 查补丁号与时间戳 |
| [补丁详情 · 7.42a](https://www.dota2.com/datafeed/patchnotes?version=7.42a&language=schinese) | 顶层 `heroes`、`items`、`general_notes` 等 | 定位本次变更，决定哪些场景需要重新验证 |

英雄与物品详情接口按 ID 查询当前数据。查询旧版补丁说明不会把详情接口切换到旧版。离线复现依赖保存的原始响应或固定提交的配置文件。

## 示例 · 从技能配置到一次决策

以下数值已在客户端 `7045` 的 VPK 和官网详情中交叉核对。核对时官网最新补丁为 `7.42a`。

1. 在斧王详情里按 `name = axe_culling_blade` 找到淘汰之刃，再按 `name = damage` 读取 `special_values[].values_float`，基础伤害为 `[275, 375, 475]`。跳刀详情中的 `blink_range` 为 `1200`。
2. 若大招为二级，静态表给出的基础伤害是 375。Lua 再上报当前可读取的技能参数、目标生命、可见性和保护状态。Rust 结合预计命中时间估算能否击杀，未知值要保留为未知。
3. Rust 给出目标和意图，Lua 执行前重新检查。目标进入战争迷雾时取消需要可见单位的施法。回执记录取消原因，供赛后 Agent 区分策略判断失误和执行条件变化。

**对齐规则**　静态表使用内部名，例如 `npc_dota_hero_axe`、`axe_culling_blade` 和 `item_blink`。[通信示例](02-architecture.md#protocol)中的 `axe` 是简写。英雄类型 ID、玩家 ID 与局内单位 ID 分开保存，示例中的 `target = 17` 由 Lua 在本局内映射回有效单位，不能用英雄类型 ID 替代。每次导入记录补丁号、客户端构建号、来源提交或原始响应校验值，以及解析器版本。局内可读的实际数值优先用于执行，差异写入日志供排查。

## 第三方参考

- [SteamTracking](https://github.com/SteamTracking/GameTracking-Dota2/tree/master/game/dota/pak01_dir/scripts/npc) 用于研究历史版本差异，保留[旧草稿参考的配置提交](https://github.com/SteamTracking/GameTracking-Dota2/commit/a6846078c37ce3f64bb79f5d2e8cae51a21718f1)便于追溯。
- [Dotabuff d2vpkr](https://github.com/dotabuff/d2vpkr) 用于研究文件提取和目录组织。
- [OpenDota](https://github.com/odota/core) 可参考比赛数据组织方式。[OpenHyperAI](https://github.com/forest0xia/dota2bot-OpenHyperAI) 可参考脚本如何使用技能和物品数据。

以上项目均不参与监测、生成基线或判定配置是否正确。官方来源不可用时保留上次验证结果。
