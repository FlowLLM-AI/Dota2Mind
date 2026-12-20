-- Only installed in the isolated fixed Radiant slot 2 match.
local run = require(GetScriptDirectory() .. "/axe_run")
local bridge = require(GetScriptDirectory() .. "/axe_heartbeat")
local sense = require(GetScriptDirectory() .. "/axe_sense")
local home = Vector(-7100, -6600, 0)
local life, seq, alive, recovering = 0, 0, false, false
local nextThink, nextShop, nextDelivery, nextRequest, busy = -1000,-1000,-1000,-1000,-1000
local pending, casting
local clearAfter = -1000
local options = require(GetScriptDirectory() .. "/axe_options")
local waveMode = options.wave
local route = options.route and require(GetScriptDirectory() .. "/axe_route")
local growth = require(GetScriptDirectory() .. "/axe_growth")
local safeAfter = -1000
local skills = {"axe_culling_blade", "axe_counter_helix", "axe_berserkers_call", "axe_battle_hunger"}
local items = require(GetScriptDirectory() .. "/axe_items")
local buy, statusAt = 1, -1000
local training

local function grow(b,t)
    if t < nextShop then return end
    nextShop = t + 0.6
    if training then
        local a = b:GetAbilityByName(training.name)
        if a and a:GetLevel()>training.level then
            bridge.log(string.format("AXE_TRAINED %d %s %d %d %d",life,training.name,
                a:GetLevel(),training.points,b:GetAbilityPoints()))
        end
        training = nil
    end
    if b:GetAbilityPoints() > 0 then
        local choices = options.growth and growth.choices(b,skills) or skills
        for _,name in ipairs(choices) do
            local a = b:GetAbilityByName(name)
            if a and a:CanAbilityBeUpgraded() and b:GetLevel() >= a:GetHeroLevelRequiredToUpgrade() then
                if options.growth then
                    training = {name=name,level=a:GetLevel(),points=b:GetAbilityPoints()}
                end
                b:ActionImmediate_LevelAbility(name)
                bridge.log("AXE_LEVEL "..life.." "..name.." "..a:GetLevel())
                break
            end
        end
    end
    if options.growth and not casting and t>=busy then growth.equip(b) end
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

local function observe(b,t,record)
    local health,maxHealth=b:GetHealth(),b:GetMaxHealth()
    if maxHealth<=0 or health<=0 then return end
    if health==maxHealth+1 then health=maxHealth end
    local hp=math.min(100,math.floor(100*health/maxHealth))
    local heroes=b:GetNearbyHeroes(1150,true,BOT_MODE_NONE)
    local allies=b:GetNearbyHeroes(1150,false,BOT_MODE_NONE)
    local creeps=b:GetNearbyLaneCreeps(850,true)
    local towers=b:GetNearbyTowers(1050,true)
    if not heroes or not allies or not creeps or not towers then return end
    local h,d,n,support=nil,1200,0,0
    local raw,focus=0,0
    for _,u in ipairs(heroes) do
        if visible(u) then
            n=n+1
            local dist=GetUnitToUnitDistance(b,u)
            if dist<d then h,d=u,dist end
            local dps=math.max(0,u:GetAttackDamage())/math.max(0.1,u:GetSecondsPerAttack())
            raw=raw+dps
            if u:GetAttackTarget()==b then focus=focus+dps end
        end
    end
    local nearby=false
    for _,u in ipairs(allies) do
        if visible(u) and u:GetPlayerID()~=2 and not u:IsIllusion() then
            support=support+1
            if h and GetUnitToUnitDistance(u,h)<950 then nearby=true end
        end
    end
    local loss=sense.damage(t,health)
    recovering=hp<=22 or (hp<=32 and (n>0 or loss>0)) or (recovering and hp<75)
    local tower=towers[1]
    local danger=towerRisk(b,towers,t)
    local deep=support==0 and GetUnitToLocationDistance(b,home)>(t>=720 and 5200 or 10500)
    local creep,last,predicted=sense.creep(b,t,creeps,visible)
    local r,q,w=b:GetAbilityByName(skills[1]),b:GetAbilityByName(skills[3]),b:GetAbilityByName(skills[4])
    local target,spells={},{blade=r,call=q,hunger=w}
    local impact,damage,grave=0,0,false
    if h then
        impact=math.ceil(h:GetHealth()+math.max(0,h:GetHealthRegen())*0.6)
        grave=h:HasModifier("modifier_dazzle_shallow_grave")
        if ready(b,r) and d<=r:GetCastRange() and not h:IsMagicImmune()
            and not h:HasModifier("modifier_item_aeon_disk_buff")
            and not h:HasModifier("modifier_abaddon_borrowed_time")
            and not h:HasModifier("modifier_oracle_false_promise_timer") then
            damage=r:GetSpecialValueInt("damage")
            if impact<=damage then target.blade=h end
        end
        if ready(b,q) and d<=q:GetSpecialValueInt("radius")-30 then target.call=h end
        if ready(b,w) and d<=w:GetCastRange() and not h:IsMagicImmune() then target.hunger=h end
        if d<=500 and not visible(tower) and not h:IsAttackImmune() then target.fight=h end
        spells.mail=sense.item(b,"item_blade_mail")
        if spells.mail and (focus>0 or d<500) then target.mail=h end
        spells.blink=sense.item(b,"item_blink")
        if spells.blink and ready(b,q) and not b:IsRooted() and nearby and hp>=68
            and support+1>=n and d>=380 and d<=math.min(1000,spells.blink:GetSpecialValueInt("blink_range"))
            and sense.landingSafe(b,h) then target.blink=h end
    end
    if not b:IsDisarmed() then
        target.last,target.farm=last and creep or nil,creep
        local building=tower or (b:GetNearbyBarracks(850,true) or {})[1] or GetAncient(TEAM_DIRE)
        if visible(building) and GetUnitToUnitDistance(b,building)<900 then target.push=building end
    else target.fight=nil end
    local data={hp,n,support,bit(recovering),bit(danger),bit(target.blade),bit(target.call),
        bit(target.hunger),bit(target.last),bit(target.fight),bit(target.farm),bit(target.push),
        2,health,maxHealth,math.floor(b:GetArmor()*10),math.floor(d),math.floor(raw),
        math.floor(focus),loss,bit(deep),impact,damage,bit(grave),bit(target.mail),bit(target.blink)}
    local wave
    if waveMode then
        if n>0 or danger or loss>0 then safeAfter=t+4 end
        if deep and t>=safeAfter and hp>=60 and t>=720 then
            wave=sense.wave(b,home,creep)
        end
        data[13],data[27]=3,bit(wave)
    end
    if options.guard then
        data[13],data[27],data[28]=4,bit(wave),bit(sense.exposed(t,data,record))
    end
    return {data=data,target=target,spells=spells,deep=deep,predicted=predicted,wave=wave}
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

local function move(b,name,t,wave)
    if b:IsRooted() then return "blocked" end
    local lane = t<900 and LANE_TOP or LANE_MID
    local pos = home
    if name=="wave" then pos=wave
    elseif name=="group" then pos=sense.rally(b,home)
    elseif name=="lane" then pos=GetLaneFrontLocation(TEAM_RADIANT,lane,-160)
    end
    if not pos then return "missing" end
    if route and (name=="back" or name=="heal") then
        route.issue(b,home,options.route,t,run.." "..life.." "..seq,name,bridge.log)
    else
        b:Action_MoveToLocation(pos)
    end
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
    local enemies,allies=o.data[2],o.data[3]
    local exposed=enemies>0 and allies==0 and (o.deep or o.data[1]<60 or enemies>1)
    if o.data[28]==1 and (allies==0 or (allies==1 and enemies~=1)) then exposed=true end
    if exposed and name~="back" and name~="heal" and name~="blade" and name~="mail" then return "unsafe" end
    if name=="heal" or name=="back" or name=="group" or name=="lane" then return move(b,name,t) end
    if name=="wave" then
        if not o.wave then return "changed" end
        return move(b,name,t,o.wave)
    end
    if waveMode and name=="farm" and o.deep and not o.wave then return "unsafe" end
    local u=o.target[name]
    if not u or u~=p.target[name] or not visible(u) then return "changed" end
    if (name=="push" or name=="fight") and o.data[3]==0 then return "unsafe" end
    local a=o.spells[name]
    if a then
        if name=="blink" then
            b:Action_UseAbilityOnLocation(a,u:GetLocation())
        elseif name=="call" or name=="mail" then
            b:Action_UseAbility(a)
        else
            b:Action_UseAbilityOnEntity(a,u)
        end
        casting={key=p.key,name=name,ability=a,target=u,origin=b:GetLocation(),untilTime=t+1.25}
        busy=t+0.5
    else
        if name=="last" and o.predicted then bridge.log("AXE_FORECAST "..p.key) end
        b:Action_AttackUnit(u,name=="last")
        busy=t+math.max(0.42,b:GetAttackPoint()+0.12)
    end
    return "sent"
end

-- Blink and Call have a single owner. A cooldown caused by damage alone
-- is insufficient evidence of landing. Never retarget another visible unit.
local function progress(b,t)
    local s=casting
    local jumped=s.name=="blink"
    local confirmed=s.ability:GetCooldownTimeRemaining()>0
    if jumped then confirmed=confirmed and GetUnitToLocationDistance(b,s.origin)>250 end
    if not confirmed and t<s.untilTime then return true end
    casting=nil
    local status=confirmed and "cooldown" or "unknown"
    if s.name=="follow" then
        bridge.log("AXE_CHAIN "..s.key.." "..status)
    else
        bridge.log("AXE_CAST "..s.key.." "..s.name.." "..status)
    end
    if not jumped or not confirmed then return false end
    local q=b:GetAbilityByName(skills[3])
    local u=s.target
    if t>s.untilTime or not canAct(b) or not visible(u) or not ready(b,q)
        or GetUnitToUnitDistance(b,u)>q:GetSpecialValueInt("radius")-15
        or b:GetHealth()<b:GetMaxHealth()*0.45 or towerRisk(b,b:GetNearbyTowers(1050,true) or {},t) then
        bridge.log("AXE_CHAIN "..s.key.." cancelled")
        return false
    end
    b:Action_UseAbility(q)
    casting={key=s.key,name="follow",ability=q,untilTime=t+1.25}
    bridge.log("AXE_CHAIN "..s.key.." sent")
    busy=t+0.5
    return true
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
        sense.reset()
        if route then route.reset() end
        safeAfter=t+4
        bridge.log("AXE_LIFE "..life.." "..seq)
    end
    if t<nextThink then return end
    nextThink=t+0.06
    bridge.tick()
    if route then route.sample(b,t,bridge.log) end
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
    if options.growth and options.drill then return end
    if casting and progress(b,t) then return end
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
            bridge.log(string.format("AXE_LATENCY %s %.3f %.3f",p.key,(RealTime()-p.real)*1000,(t-p.at)*1000))
            local outcome=execute(b,observe(b,t),p,name,t)
            bridge.log("AXE_OUT "..p.key.." "..name.." "..outcome)
            if outcome=="unsafe" and canAct(b) then move(b,"back",t) end
        end
    elseif t>=nextRequest then
        local o=observe(b,t,true)
        if o then request(o,t) else fallback(b,t) end
    end
end
