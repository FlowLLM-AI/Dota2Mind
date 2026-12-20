-- Passive observer. No orders, no shared plan, no waiting for Rust.
local S={}
local utils=require(GetScriptDirectory().."/FunLib/utils")
local function log(line)
    local old=utils.DebugMode
    utils.DebugMode=true
    print(line)
    utils.DebugMode=old
end

local function send(bot,kind,u,values)
    local key=string.format("%d %s %.3f %d",bot:GetPlayerID(),kind,DotaTime(),u:GetPlayerID())
    local body=key.." "..table.concat(values," ")
    log("MIND_SH_IN "..body)
    local req=CreateHTTPRequest(":4102")
    local sent=RealTime()
    req:SetHTTPRequestRawPostBody("application/json",'"'..body..'"')
    req:Send(function(reply)
        local result=reply and reply.Body or ""
        if result:sub(1,#key+2)~='"'..key.." " or result:sub(-1)~='"' then
            log("MIND_SH_BAD "..key)
            return
        end
        log(string.format("MIND_SH_OUT %s %.3f %.3f %s",key,DotaTime(),1000*(RealTime()-sent),
            result:sub(#key+3,-2)))
    end)
end

-- Enemy IsIllusion is not available to this bot. Do not ask the engine for hidden identity.
local function visible(u)
    return u and not u:IsNull() and u:CanBeSeen() and u:IsAlive() and u:IsHero()
        and u:GetPlayerID()>=5 and u:GetPlayerID()<10
end

local function cast(bot,q,u,old)
    if not visible(u) then return end
    local key=bot:GetPlayerID()==1 and "brain_sap_damage" or "damage"
    local protected=u:IsInvulnerable() or u:HasModifier("modifier_abaddon_borrowed_time")
        or u:HasModifier("modifier_oracle_false_promise_timer") or u:HasModifier("modifier_item_aeon_disk_buff")
    send(bot,"cast",u,{q:GetLevel(),u:GetHealth(),u:GetMaxHealth(),u:GetHealthRegen(),
        q:GetSpecialValueInt(key),old,u:HasModifier("modifier_dazzle_shallow_grave") and 1 or 0,
        protected and 1 or 0,GetUnitToUnitDistance(bot,u),q:GetCastRange(),bot:GetCurrentMovementSpeed()})
end

local function sample(bot)
    local closest,nearest=nil,1400
    local dps,focus=0,0
    for _,u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if visible(u) then
            local dist=GetUnitToUnitDistance(bot,u)
            if dist<nearest then closest,nearest=u,dist end
            if dist<=u:GetAttackRange()+75 then
                -- A negative visible reading cannot cancel another attacker's contribution.
                local raw=u:GetAttackDamage()
                if raw<0 then
                    log(string.format("MIND_RISK_FLOOR %d %.3f %d %s",bot:GetPlayerID(),
                        DotaTime(),u:GetPlayerID(),tostring(raw)))
                end
                local rate=math.max(0,raw)/math.max(0.1,u:GetSecondsPerAttack())
                dps=dps+rate
                if u:GetAttackTarget()==bot then focus=focus+rate end
            end
        end
    end
    if not closest then return end
    local eta=99
    for _,a in ipairs(GetUnitList(UNIT_LIST_ALLIED_HEROES)) do
        if a and not a:IsNull() and a:IsAlive() and not a:IsIllusion() and a:GetPlayerID()~=bot:GetPlayerID() then
            local gap=math.max(0,GetUnitToUnitDistance(a,closest)-a:GetAttackRange())
            eta=math.min(eta,gap/math.max(1,a:GetCurrentMovementSpeed()))
        end
    end
    local mode=bot:GetActiveMode()
    local state=mode==BOT_MODE_RETREAT and "retreat" or mode==BOT_MODE_ATTACK and "attack" or "other"
    send(bot,"risk",closest,{state,bot:GetHealth(),bot:GetArmor(),nearest,dps,focus,eta})
end

-- Modules can be shared by the whole team. Each hero needs an independent clock.
local last={}
function S.tick(bot,t)
    local id=bot:GetPlayerID()
    if id~=1 and id~=2 then return end
    if t-(last[id] or -100)<3.01 or GetGameState()~=GAME_STATE_GAME_IN_PROGRESS then return end
    last[id]=t
    local ok,err=pcall(sample,bot)
    if not ok then log("MIND_SH_ERROR risk "..tostring(err)) end
end

function S.cast(...)
    local ok,err=pcall(cast,...)
    if not ok then log("MIND_SH_ERROR cast "..tostring(err)) end
end
return S
