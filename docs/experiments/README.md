# 实验记录与复现入口

[设计索引](../design.md) · [启动与复测](../../scripts/linux/README.md) · [评测口径](../05-evaluation.md)

先确认要复现哪一个结论。同一批日志在多篇设计里被引用时，只计一次。下表中的命令在仓库根目录执行，真实对战需先按运行说明设置 `DOTA2_HOME`。

| 问题 | 证据 | 怎样复核 |
| --- | --- | --- |
| 安装是否完整、无界面启动有多快 | [Linux 安装与加速](linux-validation.md) | `bash scripts/linux/dota.sh check` 只检查文件，开局看[真实回包](../../scripts/linux/README.md) |
| 空技能、队列、物品错误是谁触发的 | [兼容性与对照](openhyperai-compatibility.md) | 核对上游提交与运行副本，按场景查错误栈、警告和回退 |
| 能否自然完赛、自动换边、四路并发 | [完整对局](full-matches.md) | [复核旧批次](../../scripts/linux/README.md#evaluation)。10 场配对记录与 2 场诊断分别列出 |
| 单次伤害、两次命中怎样算 | [单次结算](damage.md) · [两击顺序](../07-combat-engine.md) | [旧日志重算](../../scripts/linux/README.md#damage) · [真实组合施法](../../scripts/linux/README.md#combo) |
| 多核推演花多久、跳刀和刃甲是否真的生效 | [斧王第二轮](axe-multicore.md) | [固定输入回放和连招实测](../../scripts/linux/README.md#axe)。单独统计 Rust 计算和局内往返 |
| 如何打磨斧王的撤退和对线 | [撤退路线](axe-pipeline.md#route)与[补刀试验](axe-pipeline.md#lane) | 完整局复核路线和阵亡，15 分钟短局分开核对实际正补和提交指令 |
| 斧王实际做了什么、购买是否合成、旧指令是否被丢弃 | [单英雄接管](axe.md) | [启动与逐条重放](../../scripts/linux/README.md#axe)。只统计已收到的决策，另列失联、取消和死亡中断 |
| 真实比赛的预测能否及时、准确 | [四场旁观](shadow.md) | [只读复查](../../scripts/linux/README.md#shadow)。前三局用于诊断，第四局单列 |
| Lua 能看到什么、谁能发动作 | [原生查询](../01-bot-api.md#native-check) · [取消](../01-bot-api.md#actions) · [跳吼](../01-bot-api.md#blink) | 在对应专题保留逐帧证据，避免拆开操作和结果 |
| 团队计划、时机与吞吐 | [多核](../02-architecture.md#cpu) · [十人](../02-architecture.md#bridge) · [双人](../02-architecture.md#duo) · [动态决策](../02-architecture.md#adaptive) | 分开统计离线推演、上报、实际动作和场景收益 |
| 版本快照与动态修正 | [静态快照及局内校验](../03-metadata.md#scoring) · [动态参数](../03-metadata.md#dynamic) | 使用原局快照，逐项核实装备与天赋 |

## 新记录最少写什么

1. **问题与比较方式。** 写明要排除的其他解释、主指标、截止条件、失败处理和哪些案例留作复验。
2. **环境与身份。** 保存构建、客户端、快照、源码提交、实际加载文件摘要、对局编号、阵营、英雄、请求倍速和资源限制。修改前后独立分组。
3. **执行与复查。** 区分会启动游戏的命令和只读复查。记录原始文件名、有效分母、异常数量、复现失败的最小输入和实际耗时。
4. **结论与边界。** 哪项结论可以采用，哪项仅作诊断，哪些机制没有覆盖。关联对应设计和下一轮回归场景。

原始游戏文件、登录缓存、验证码及带身份信息的日志留在私有环境。公开记录只写必要的去标识化数据和复查方法。复查应从受信的源码编译，不运行档案里的二进制文件。
