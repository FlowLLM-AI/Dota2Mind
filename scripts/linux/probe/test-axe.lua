-- Exercise the actual hero entry point with controlled callback timing.
-- Run from the repository root with stock Lua 5.1 or 5.2.
local now, hp, alive = 0, 100, true
local history, requests, moves, attacks = {}, {}, {}, {}
local tower, target, cover, aggro
local function no() return false end
local function yes() return true end
local function zero() return 0 end
local function empty() return {} end
local function unit()
    return {IsNull=no, CanBeSeen=yes, IsAlive=yes, IsInvulnerable=no,
            GetAttackRange=function() return 700 end, GetAttackTarget=function() return aggro end}
end
local bot = {
    IsAlive=function() return alive end, IsIllusion=no, IsChanneling=no, IsCastingAbility=no,
    IsStunned=no, IsUsingAbility=no, IsDisarmed=no, IsRooted=no,
    GetUnitName=function() return "npc_dota_hero_axe" end, GetPlayerID=function() return 2 end,
    GetHealth=function() return hp end, GetMaxHealth=function() return 100 end, GetLevel=function() return 1 end,
    GetGold=zero, GetAbilityPoints=zero, GetItemInSlot=no, GetStashValue=zero, GetCourierValue=zero,
    GetAbilityByName=no, GetNearbyHeroes=empty, GetNearbyBarracks=empty,
    GetNearbyLaneCreeps=function(_,_,enemy) return enemy and {target} or cover end,
    GetNearbyTowers=function() return {tower} end, GetAttackPoint=function() return 0.3 end,
    IsMuted=no, GetArmor=zero, GetAttackRange=function() return 150 end,
    GetCurrentMovementSpeed=function() return 300 end,
    GetAttackDamage=function() return 55 end,
    Action_MoveToLocation=function(_,pos) moves[#moves+1]=pos end,
    Action_AttackUnit=function(_,u) attacks[#attacks+1]=u end
}
TEAM_RADIANT, GAME_STATE_GAME_IN_PROGRESS = 2, 5
GetTeam=function() return TEAM_RADIANT end
GetBot=function() return bot end
GetGameState=function() return GAME_STATE_GAME_IN_PROGRESS end
DotaTime=function() return now end
RealTime=function() return now/4 end
Vector=function(x,y) return {x=x,y=y} end
GetUnitToLocationDistance=function() return 300 end
GetUnitToUnitDistance=function() return 300 end
GetLaneFrontLocation=function() return "lane" end
GetAncient=no
GetItemCost=function() return 100 end
GetScriptDirectory=function() return "mock" end
package.loaded["mock/axe_run"]="test"
package.loaded["mock/axe_options"]={}
for _,name in ipairs({"farm","initiate","retreat","route"}) do
    package.loaded["mock/tasks/"..name]=dofile("bots/tasks/"..name..".lua")
end
package.loaded["mock/axe_growth"]=dofile("bots/axe/axe_growth.lua")
package.loaded["mock/axe_items"]={}
package.loaded["mock/axe_sense"]=dofile("bots/axe/axe_sense.lua")
package.loaded["mock/axe_heartbeat"]={tick=no,log=function(line) history[#history+1]=line end}

function CreateHTTPRequest()
    local p={}
    function p:SetHTTPRequestRawPostBody(_,body)
        self.payload=body
        self.key=assert(body:match('^"(test %d+ %d+) '))
        self.tower=assert(body:match('^"test %d+ %d+ %d+ %d+ %d+ %d+ (%d) '))
    end
    function p:Send(callback)
        requests[#requests+1]=self
        self.reply=function(action,key) callback({Body='"'..(key or self.key)..' '..action..'"'}) end
    end
    return p
end
dofile("bots/axe/bot_axe.lua")
local function step(t)
    now=t
    Think()
    return requests[#requests]
end
local function logged(pattern)
    for _,s in ipairs(history) do if s==pattern then return true end end
    return false
end

hp=101
local first=step(0)
assert(first.payload:find(" 2 100 100 ",1,true))
hp=100
alive=false
step(0.1)
alive=true
local second=step(0.2)
assert(second.key=="test 2 2")
first.reply("lane")
step(0.3)
assert(#moves==0)
second.reply("lane")
second.reply("heal")
assert(#moves==0) -- asynchronous handlers may only fill the inbox
step(0.4)
assert(#moves==1 and moves[1]=="lane")
second.reply("lane")
step(0.5)
assert(#moves==1)

local third=step(1)
third.reply("lane",first.key)
step(1.1)
assert(logged("AXE_DROP test 2 3 invalid") and #moves==1)
local fourth=step(1.4)
hp=20
step(2.4)
assert(logged("AXE_DROP test 2 4 expired") and #moves==2 and moves[2].x<0)
fourth.reply("lane")
hp=100
local fifth=step(3)
fifth.reply("lane")
tower=unit()
cover={}
step(3.1)
assert(logged("AXE_OUT test 2 5 lane unsafe") and #moves==3)
cover={unit(),unit()}
aggro=cover[1]
local sixth=step(3.45)
assert(sixth.tower=="0")
sixth.reply("push")
aggro=bot
step(3.55)
assert(logged("AXE_OUT test 2 6 push unsafe") and #attacks==0)
aggro=cover[1]
local seventh=step(3.9)
assert(seventh.tower=="1")
seventh.reply("back")
step(4.0)
assert(#moves==5)
tower=nil
target=unit()
target.GetHealth=function() return 30 end
target.GetActualIncomingDamage=function() return 55 end
local eighth=step(7)
eighth.reply("last")
target.CanBeSeen=no
step(7.1)
assert(logged("AXE_OUT test 2 8 last changed") and #attacks==0)
target.CanBeSeen=yes
local ninth=step(7.4)
ninth.reply("last")
step(7.5)
assert(#attacks==1 and attacks[1]==target)
print("Axe callback, life, timeout, tower and last-hit checks passed.")

-- Predict a last hit that is not available yet, but skip a creep already
-- expected to die. A gap in sight discards the damage rate.
local Farm=package.loaded["mock/tasks/farm"]
local Retreat=package.loaded["mock/tasks/retreat"]
local farm,retreat=Farm.new(),Retreat.new()
local creep=unit()
local value=132
creep.GetHealth=function() return value end
creep.GetActualIncomingDamage=function() return 55 end
farm:reset(0)
local function checkCreep(t,list)
    return farm:creep(bot,t,list,function(u) return u:CanBeSeen() end)
end
checkCreep(0,{creep})
value=96
local u,last,predicted=checkCreep(0.5,{creep})
assert(u==creep and last and predicted)
local other=Farm.new()
local _,otherLast=other:creep(bot,0.5,{creep},yes)
assert(not otherLast) -- the other player has no damage history for this creep
value=10
assert(not checkCreep(0.6,{creep}))
checkCreep(0.7,{})
value=93
u,last=checkCreep(0.8,{creep})
assert(u==creep and not last)
value=65
assert(select(2,checkCreep(1.3,{creep})))
farm:reset(1.3)
assert(not select(2,checkCreep(1.4,{creep})))
assert(retreat:damage(1,600)==0 and retreat:damage(1.7,400)==200)
local partner=Retreat.new()
assert(partner:damage(1.7,400)==0)
retreat:updateRecovery({hp=20,enemies=1,loss=200})
assert(retreat.recovering and not partner.recovering)
retreat:reset(0)
assert(not retreat.recovering and retreat:damage(1.8,320)==0)
print("Creep forecast and damage history checks passed.")

-- Same handle disappears between landing and Call. No retarget or replay.
local enemy,ally=unit(),unit()
local distance,travel=720,0
local daggerCD,callCD,mailCD=0,0,0
local blinks,calls,mails=0,0,0
local q={GetLevel=function() return 1 end,IsFullyCastable=yes,GetSpecialValueInt=function() return 315 end,
    GetCooldownTimeRemaining=function() return callCD end}
local dagger={GetName=function() return "item_blink" end,IsFullyCastable=function() return daggerCD==0 end,
    GetSpecialValueInt=function() return 1200 end,GetCooldownTimeRemaining=function() return daggerCD end}
local mail={GetName=function() return "item_blade_mail" end,IsFullyCastable=function() return mailCD==0 end,
    GetCooldownTimeRemaining=function() return mailCD end}
function bot:GetItemInSlot(slot)
    if slot==0 then return dagger end
    if slot==1 then return mail end
end
function bot:GetAbilityByName(name) if name=="axe_berserkers_call" then return q end end
bot.GetLocation=function() return "origin" end
bot.IsSilenced=no
function bot:Action_UseAbilityOnLocation(a,pos)
    assert(a==dagger and pos=="landing")
    blinks=blinks+1
    daggerCD=15
end
function bot:Action_UseAbility(a)
    if a==q then calls=calls+1; callCD=12
    else assert(a==mail); mails=mails+1; mailCD=25 end
end
enemy.GetLocation=function() return "landing" end
enemy.GetHealth=function() return 600 end
enemy.GetHealthRegen=zero
enemy.HasModifier=no
enemy.IsAttackImmune=no
enemy.GetAttackDamage=function() return 60 end
enemy.GetSecondsPerAttack=function() return 1 end
enemy.GetAttackTarget=no
ally.GetPlayerID=function() return 1 end
ally.IsIllusion=no
function bot:GetNearbyHeroes(_,opponent) return opponent and {enemy} or {ally} end
GetUnitToUnitDistance=function() return distance end
GetUnitToLocationDistance=function(_,pos) return pos=="origin" and travel or 500 end
IsLocationPassable=yes
target=nil
step(9).reply("blink")
step(9.1)
assert(blinks==1 and calls==0)
enemy.CanBeSeen=no
distance,travel=80,670
step(9.2)
assert(logged("AXE_CHAIN test 2 10 cancelled") and calls==0)
enemy.CanBeSeen=yes
distance,travel,daggerCD=720,0,0
step(11).reply("blink")
step(11.1)
distance,travel=80,680
step(11.2)
step(11.3)
assert(blinks==2 and calls==1 and logged("AXE_CHAIN test 2 11 cooldown"))
step(12).reply("mail")
step(12.1)
step(12.2)
assert(mails==1 and logged("AXE_CAST test 2 12 mail cooldown"))
print("Axe landing, fog cancellation, Call and Blade Mail checks passed.")

-- A delayed lane order must not send Axe back into a newly exposed position.
package.loaded["mock/axe_options"].guard=true
bot.GetNearbyHeroes=empty
local laneOrder=step(720)
assert(laneOrder.payload:match(' 4 .+ 0 0"$'))
laneOrder.reply("lane")
local function alone(_,_,opponent) return opponent and {enemy} or {} end
bot.GetNearbyHeroes=alone
distance=690
step(720.1)
assert(logged("AXE_OUT test 2 13 lane unsafe"))
local contact=step(720.5)
assert(contact.payload:match(' 0 1"$'))
contact.reply("back")
step(720.6)
bot.GetNearbyHeroes=empty
local lost=step(722.9)
assert(lost.payload:match(' 0 1"$'))
lost.reply("back")
step(723)
assert(step(723.4).payload:match(' 0 0"$'))
local sample={enemies=1,allies=0,distance=690,focus=0,loss=0,deep=false}
retreat:reset(0)
assert(not retreat:exposed(719,sample,true))
assert(retreat:exposed(720,sample,false))
sample.enemies=0
assert(not retreat:exposed(720.1,sample,true))
sample.enemies=1
assert(retreat:exposed(721,sample,true))
sample.enemies=0
assert(not partner:exposed(723.499,sample,true))
assert(retreat:exposed(723.499,sample,true))
assert(not retreat:exposed(723.5,sample,true))
sample.enemies=2
assert(retreat:exposed(730,sample,true))
retreat:reset(0)
sample.enemies=0
assert(not retreat:exposed(730.1,sample,true))
print("Retreat guard, stale order veto, expiry and life reset checks passed.")

-- Do not redirect to a different creep or farm a faraway wave.
LANE_TOP,LANE_MID,LANE_BOT=1,2,3
local fronts={{x=8100,y=0},{x=9200,y=3500},{x=7000,y=0}}
local base={x=0,y=0}
GetLaneFrontLocation=function(_,lane) return fronts[lane] end
GetUnitToLocationDistance=function(a,pos)
    if a==creep then return distance end
    return math.abs(pos.x-6000)
end
creep.GetLocation=function() return "creep" end
assert(Farm.wave(bot,base,nil)==fronts[3])
local quiet={hp=80,deep=true,tower=false,enemies=0,loss=0}
farm:reset(720)
assert(not farm:offerWave(bot,base,nil,723.9,quiet))
assert(farm:offerWave(bot,base,nil,724,quiet)==fronts[3])
assert(not farm:offerWave(bot,base,nil,725,{hp=80,deep=true,tower=true,enemies=0,loss=0}))
assert(not farm:offerWave(bot,base,nil,728,quiet))
assert(other:offerWave(bot,base,nil,728,quiet)==fronts[3])
distance=4500
assert(Farm.wave(bot,base,creep)=="creep")
distance=10100
assert(Farm.wave(bot,base,creep)==nil)
IsLocationPassable=no
assert(Farm.wave(bot,base,nil)==nil)
print("Wave range and selection checks passed.")

local growth=package.loaded["mock/axe_growth"]
local learned={}
bot.GetAbilityByName=function(_,name)
    return {GetLevel=function() return learned[name] or 0 end}
end
local level=9
bot.GetAbilityPoints=function() return 1 end
bot.GetLevel=function() return level end
local function choice()
    return growth.choices(bot,{"ult","passive"})[2]
end
assert(choice()=="passive")
level=10
assert(choice()=="special_bonus_unique_axe_8")
learned[choice()]=1
level=13
assert(choice()==nil)
level=14
bot.GetAbilityPoints=function() return 2 end
assert(choice()==nil)
level=15
assert(choice()=="special_bonus_unique_axe_7")
learned["special_bonus_unique_axe"]=1
assert(choice()=="passive")
level=27
assert(choice()=="special_bonus_unique_axe_culling_blade_speed_duration")
local slots={[0]="item_quelling_blade",[1]="item_bracer",[2]="item_blink",[3]="item_blade_mail",
    [4]="item_phase_boots",[5]="item_sange_and_yasha",[8]="item_basher"}
bot.GetItemInSlot=function(_,i)
    if slots[i] then return {GetName=function() return slots[i] end} end
end
local swaps=0
bot.ActionImmediate_SwapItems=function(_,i,j)
    assert(i==8 and j==0)
    slots[i],slots[j]=slots[j],slots[i]
    swaps=swaps+1
end
bot.WasRecentlyDamagedByAnyHero=yes
growth.equip(bot)
bot.WasRecentlyDamagedByAnyHero=no
bot.GetNearbyHeroes=function() return {enemy} end
growth.equip(bot)
assert(swaps==0)
bot.GetNearbyHeroes=empty
growth.equip(bot)
growth.equip(bot)
assert(swaps==1 and slots[0]=="item_basher" and slots[8]=="item_quelling_blade")
print("Talent tiers and safe backpack promotion checks passed.")

local route=package.loaded["mock/tasks/route"].new()
local start,home,foe=Vector(0,0,0),Vector(2000,0,0),Vector(350,0,0)
IsLocationPassable=yes
local dest,angle,gain=route:choose(start,home,{foe},{},0)
assert(dest.x>0 and dest.y~=0 and angle~=0 and gain>=80)
assert(route:choose(start,home,{Vector(-200,0,0)},{},1)==home)
assert(route:choose(start,home,{}, {},1)==home)
assert(route:choose(start,foe,{foe},{},1)==foe)
IsLocationPassable=no
assert(route:choose(start,home,{foe},{},1)==home)
IsLocationPassable=yes
GetUnitToLocationDistance=zero
assert(route:choose(start,home,{foe},{unit()},1)==home)
bot.GetLocation=function() return start end
bot.GetNearbyHeroes=function() return {enemy} end
enemy.GetLocation=function() return foe end
bot.GetNearbyTowers=empty
local lines={}
local function log(line) lines[#lines+1]=line end
for _,mode in ipairs({"shadow","live"}) do
    route:reset()
    route:issue(bot,home,mode,1,"test 1 1","back",log)
    assert((moves[#moves]==home)==(mode=="shadow"))
    route:sample(bot,1.2,log)
    assert(lines[#lines]:match("^MIND_ROUTE "))
    route:sample(bot,1.4,log)
    assert(lines[#lines]:match("^MIND_STEP "))
end
assert(#lines==4)
enemy.CanBeSeen=no
enemy.GetLocation=function() error("hidden enemy") end
route:issue(bot,home,"live",2,"test 1 2","heal",log)
assert(moves[#moves]==home)
route:reset()
route:sample(bot,3,log)
assert(#lines==5)
print("Retreat path, tower, visibility, shadow and displacement checks passed.")

-- Same-target retry is opt-in and never overrides the hero's safety veto.
bot.GetNearbyHeroes=empty
bot.GetNearbyTowers=empty
bot.GetAbilityPoints=zero
bot.GetAbilityByName=no
bot.GetItemInSlot=no
bot.IsDisarmed=no
hp,alive=100,true
local original,replacement=unit(),unit()
local lifeLeft=40
original.GetHealth=function() return lifeLeft end
original.GetActualIncomingDamage=function() return 55 end
original.IsAttackImmune=no
replacement.GetHealth=function() return 10 end
replacement.GetActualIncomingDamage=function() return 55 end
replacement.IsAttackImmune=no
local reach=150
GetUnitToUnitDistance=function() return reach end
GetUnitToLocationDistance=function() return 300 end
local function trial(mode,reason,used,mutate,t)
    t=t or 100
    hp,reach,lifeLeft=100,150,40
    original.CanBeSeen=yes
    original.IsAttackImmune=no
    original.IsNull=no
    bot.IsDisarmed=no
    local swap=false
    bot.GetNearbyLaneCreeps=function(_,_,opp)
        if not opp then return {} end
        if swap then return {replacement,original} end
        return {original}
    end
    package.loaded["mock/axe_options"]={laneTest=mode}
    dofile("bots/axe/bot_axe.lua")
    history,attacks={},{}
    local req=step(t)
    req.reply("last")
    swap=true
    if mutate then mutate() end
    step(t+0.2)
    if reason then
        assert(logged("MIND_LAST test 1 1 "..reason.." "..(used and "1" or "0")))
    else
        for _,msg in ipairs(history) do assert(not msg:match("^MIND_LAST ")) end
    end
    if used then
        assert(#attacks==1 and attacks[1]==original and logged("AXE_OUT test 1 1 last sent"))
    else assert(#attacks==0) end
end
trial(nil,nil,false)
trial("baseline","ready",false)
trial("finish","ready",true)
trial("finish","far",false,function() reach=151 end)
trial("finish","health",false,function() lifeLeft=65 end)
trial("finish","invalid",false,function() original.CanBeSeen=no end)
trial("finish","invalid",false,function() original.IsAttackImmune=yes end)
trial("finish","invalid",false,function() bot.IsDisarmed=yes end)
trial("finish","gone",false,function() original.IsNull=yes end)
trial("finish",nil,false,function() hp=18 end)
trial("finish",nil,false,nil,899.9)
print("Axe lane window and same-target last-hit checks passed.")
