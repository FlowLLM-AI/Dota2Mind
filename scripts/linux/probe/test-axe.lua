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
GetUnitToUnitDistance=function() return 300 end
GetLaneFrontLocation=function() return "lane" end
GetAncient=no
GetItemCost=function() return 100 end
GetScriptDirectory=function() return "mock" end
package.loaded["mock/axe_run"]="test"
package.loaded["mock/axe_items"]={}
package.loaded["mock/axe_heartbeat"]={tick=no,log=function(line) history[#history+1]=line end}

function CreateHTTPRequest()
    local p={}
    function p:SetHTTPRequestRawPostBody(_,body)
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

local first=step(0)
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
assert(logged("AXE_OUT test 2 5 lane unsafe") and #moves==2)
cover={unit(),unit()}
aggro=cover[1]
local sixth=step(3.4)
assert(sixth.tower=="0")
sixth.reply("push")
aggro=bot
step(3.5)
assert(logged("AXE_OUT test 2 6 push unsafe") and #attacks==0)
aggro=cover[1]
local seventh=step(3.8)
assert(seventh.tower=="1")
seventh.reply("back")
step(3.9)
assert(#moves==3)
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
