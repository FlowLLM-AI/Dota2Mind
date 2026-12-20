-- Only installed in the isolated fixed Radiant slot 2 match.
local run = require(GetScriptDirectory() .. "/axe_run")
local bridge = require(GetScriptDirectory() .. "/axe_heartbeat")
local home = Vector(-7100, -6600, 0)
local life, seq, alive, recovering = 0, 0, false, false
local nextThink, nextShop, nextDelivery, nextRequest, busy = -1000,-1000,-1000,-1000,-1000
local pending, casting
local clearAfter = -1000
local skills = {"axe_culling_blade", "axe_counter_helix", "axe_berserkers_call", "axe_battle_hunger"}
local items = require(GetScriptDirectory() .. "/axe_items")
local buy, statusAt = 1, -1000

local function grow(b,t)
    if t < nextShop then return end
    nextShop = t + 0.6
    if b:GetAbilityPoints() > 0 then
        for _,name in ipairs(skills) do
            local a = b:GetAbilityByName(name)
            if a and a:CanAbilityBeUpgraded() and b:GetLevel() >= a:GetHeroLevelRequiredToUpgrade() then
                b:ActionImmediate_LevelAbility(name)
                bridge.log("AXE_LEVEL "..life.." "..name.." "..a:GetLevel())
                break
            end
        end
    end
    local item = items[buy]
    if item and GetItemCost(item) > 0 and b:GetGold() >= GetItemCost(item) then
        local status = b:ActionImmediate_PurchaseItem(item)
        if status == PURCHASE_ITEM_SUCCESS then
            bridge.log("AXE_BUY "..life.." "..item)
            buy = buy + 1
        else
            bridge.log("AXE_SHOP_WAIT "..item.." "..tostring(status))
            nextShop = t + 5
        end
    end
    if t < nextDelivery or (b:GetStashValue()==0 and b:GetCourierValue()==0) then return end
    nextDelivery = t + 5
    for i=0,4 do
        local c = GetCourier(i)
        if c and c:GetPlayerID()==2 and c:IsAlive() then
            local state = GetCourierState(c)
            if state == COURIER_STATE_AT_BASE or state == COURIER_STATE_IDLE then
                if b:GetCourierValue()>0 then b:ActionImmediate_Courier(c,COURIER_ACTION_TRANSFER_ITEMS)
                else b:ActionImmediate_Courier(c,COURIER_ACTION_TAKE_STASH_ITEMS) end
            end
            break
        end
    end
end

local function visible(u)
    return u and not u:IsNull() and u:CanBeSeen() and u:IsAlive() and not u:IsInvulnerable()
end
local function ready(b,a)
    return a and a:GetLevel()>0 and not b:IsSilenced() and a:IsFullyCastable()
end
local function bit(v) return v and 1 or 0 end

-- Do not enter tower range behind a single dying creep. Wait for another
-- wave, and leave a short gap before re-engaging after taking aggro.
local function towerRisk(b,towers,t)
    for _,tower in ipairs(towers) do
        if tower and not tower:IsNull() and tower:CanBeSeen() and tower:IsAlive() then
            local aggro = tower:GetAttackTarget()
            if aggro==b then clearAfter=t+3 end
            local cover, tanking = 0, false
            for _,u in ipairs(b:GetNearbyLaneCreeps(1400,false) or {}) do
                if visible(u) and GetUnitToUnitDistance(u,tower)<=tower:GetAttackRange() then
                    cover = cover+1
                    if u==aggro then tanking=true end
                end
            end
            if not tanking or cover<2 then return true end
        end
    end
    return t<clearAfter
end

local function observe(b,t)
    local hp = math.floor(100*b:GetHealth()/b:GetMaxHealth())
    recovering = hp<=30 or (recovering and hp<85)
    local heroes = b:GetNearbyHeroes(1150,true,BOT_MODE_NONE)
    local allies = b:GetNearbyHeroes(1150,false,BOT_MODE_NONE)
    local creeps = b:GetNearbyLaneCreeps(850,true)
    local towers = b:GetNearbyTowers(1050,true)
    if not heroes or not allies or not creeps or not towers then return end
    local h,d,n,support = nil,1200,0,0
    for _,u in ipairs(heroes) do
        if visible(u) then
            n = n+1
            local dist = GetUnitToUnitDistance(b,u)
            if dist<d then h,d=u,dist end
        end
    end
    for _,u in ipairs(allies) do if u~=b and visible(u) then support=support+1 end end
    local tower = towers[1]
    local danger = towerRisk(b,towers,t)
    local creep,low
    for _,u in ipairs(creeps) do
        if visible(u) and (not low or u:GetHealth()<low) then creep,low=u,u:GetHealth() end
    end
    local last = creep and low <= creep:GetActualIncomingDamage(b:GetAttackDamage(),DAMAGE_TYPE_PHYSICAL)
    local r,q,w = b:GetAbilityByName(skills[1]), b:GetAbilityByName(skills[3]), b:GetAbilityByName(skills[4])
    local target = {}
    if h then
        if ready(b,r) and d<=r:GetCastRange() and h:GetHealth()+math.max(0,h:GetHealthRegen())<=r:GetSpecialValueInt("damage")
            and not h:IsMagicImmune() and not h:HasModifier("modifier_dazzle_shallow_grave") then target.blade=h end
        if ready(b,q) and d<=q:GetSpecialValueInt("radius")-30 then target.call=h end
        if ready(b,w) and d<=w:GetCastRange() and not h:IsMagicImmune() then target.hunger=h end
        if d<=500 and not visible(tower) then target.fight=h end
    end
    if not b:IsDisarmed() then
        target.last, target.farm = last and creep or nil, creep
        local building = tower or (b:GetNearbyBarracks(850,true) or {})[1] or GetAncient(TEAM_DIRE)
        if visible(building) and GetUnitToUnitDistance(b,building)<900 then target.push=building end
    else target.fight=nil end
    local data = {hp,n,support,bit(recovering),bit(danger),bit(target.blade),bit(target.call),
        bit(target.hunger),bit(target.last),bit(target.fight),bit(target.farm),bit(target.push)}
    return {data=data,target=target,spells={blade=r,call=q,hunger=w}}
end

local function request(o,t)
    seq=seq+1
    local key=run.." "..life.." "..seq
    local payload=key.." "..table.concat(o.data," ")
    local p={key=key,target=o.target,at=t,real=RealTime()}
    pending=p
    nextRequest=t+0.24
    bridge.log(string.format("AXE_IN %.3f %s",t,payload))
    local ok=pcall(function()
        local req=CreateHTTPRequest(":4102")
        req:SetHTTPRequestRawPostBody("application/json",'"'..payload..'"')
        req:Send(function(reply)
            if pending==p and not p.reply then p.reply=reply and reply.Body or "bad" end
        end)
    end)
    if not ok then p.reply="bad" end
end

local function move(b,name,t)
    if b:IsRooted() then return "blocked" end
    local lane = t<900 and LANE_TOP or LANE_MID
    local pos = home
    if name=="lane" then pos=GetLaneFrontLocation(TEAM_RADIANT,lane,150)
    elseif name=="back" then
        -- A front measured from our furthest creep may lie beyond the tower.
        -- Move toward our fountain instead of walking further into range.
        pos=home
    end
    if not pos then return "missing" end
    b:Action_MoveToLocation(pos)
    busy=t+0.32
    return "sent"
end

local function canAct(b)
    return not (b:IsStunned() or b:IsChanneling() or b:IsUsingAbility() or b:IsCastingAbility())
end

local function fallback(b,t)
    if not canAct(b) then return end
    local hp=b:GetHealth()/b:GetMaxHealth()
    local danger=hp<=0.30 or recovering or towerRisk(b,b:GetNearbyTowers(1050,true) or {},t)
    if danger then
        local state=move(b,"heal",t)
        bridge.log("AXE_LOCAL "..life.." "..seq.." "..state)
    end
end

local function execute(b,o,p,name,t)
    if not o then return "unavailable" end
    if (recovering and name~="heal") or (o.data[5]==1 and name~="back" and name~="heal") then
        return "unsafe"
    end
    if not canAct(b) then return "blocked" end
    if name=="heal" or name=="back" or name=="lane" then return move(b,name,t) end
    local u=o.target[name]
    if not u or u~=p.target[name] or not visible(u) then return "changed" end
    local a=o.spells[name]
    if a then
        if name=="call" then b:Action_UseAbility(a) else b:Action_UseAbilityOnEntity(a,u) end
        casting={key=p.key,name=name,ability=a,untilTime=t+1.25}
        busy=t+0.5
    else
        b:Action_AttackUnit(u,false)
        busy=t+math.max(0.42,b:GetAttackPoint()+0.12)
    end
    return "sent"
end

function Think()
    local b=GetBot()
    if not b or b:GetPlayerID()~=2 or GetTeam()~=TEAM_RADIANT or b:IsIllusion()
        or b:GetUnitName()~="npc_dota_hero_axe" then return end
    local state=GetGameState()
    if state~=GAME_STATE_PRE_GAME and state~=GAME_STATE_GAME_IN_PROGRESS then return end
    local t=DotaTime()
    if not b:IsAlive() then
        if alive then bridge.log("AXE_DEAD "..life.." "..seq) end
        alive,pending,casting=false,nil,nil
        return
    end
    if not alive then
        alive,life,recovering=true,life+1,false
        clearAfter,busy,nextRequest=t,t,t
        bridge.log("AXE_LIFE "..life.." "..seq)
    end
    if t<nextThink then return end
    nextThink=t+0.06
    bridge.tick()
    if t>=statusAt then
        statusAt=t+15
        local gear={}
        for i=0,5 do
            local a=b:GetItemInSlot(i)
            if a then gear[#gear+1]=a:GetName() end
        end
        bridge.log(string.format("AXE_STATUS %d %d %.2f %d %d %d %d %s",life,seq,t,b:GetLevel(),
            b:GetHealth(),b:GetGold(),b:GetAbilityPoints(),#gear>0 and table.concat(gear,",") or "-"))
    end
    grow(b,t)
    if casting then
        local observed=casting.ability:GetCooldownTimeRemaining()>0
        if not observed and t<casting.untilTime then return end
        bridge.log("AXE_CAST "..casting.key.." "..casting.name.." "..(observed and "cooldown" or "unknown"))
        casting=nil
    end
    if t<busy then return end
    if pending then
        local p=pending
        local expired=t-p.at>0.85 or RealTime()-p.real>0.35
        if not p.reply and not expired then return end
        pending=nil
        local name=p.reply and p.reply:match('^".+ ([a-z]+)"$')
        if not name or p.reply~='"'..p.key.." "..name..'"' or expired then
            bridge.log("AXE_DROP "..p.key.." "..(expired and "expired" or "invalid"))
            fallback(b,t)
        else
            local outcome=execute(b,observe(b,t),p,name,t)
            bridge.log("AXE_OUT "..p.key.." "..name.." "..outcome)
        end
    elseif t>=nextRequest then
        local o=observe(b,t)
        if o then request(o,t) else fallback(b,t) end
    end
end
