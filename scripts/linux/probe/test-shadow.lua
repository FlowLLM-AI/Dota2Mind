-- Exercise the real observer with a shared module and two bots at the same tick.
local requests,errors,utils={},{},{DebugMode=false}
local floorLogged=false
local clock,visible,forbidden=1,true,0
local say=print
package.loaded["bots/FunLib/utils"]=utils
function GetScriptDirectory() return "bots" end
function GetGameState() return 1 end
GAME_STATE_GAME_IN_PROGRESS=1
UNIT_LIST_ENEMY_HEROES=2
UNIT_LIST_ALLIED_HEROES=3
BOT_MODE_ATTACK=4
BOT_MODE_RETREAT=5
function DotaTime() return clock end
function RealTime() return 100 end
function GetUnitToUnitDistance() return 300 end
function print(line)
    assert(utils.DebugMode)
    if line:find("MIND_RISK_FLOOR",1,true) then floorLogged=true end
    if line:find("MIND_SH_ERROR",1,true) then errors[#errors+1]=line end
end
function CreateHTTPRequest(port)
    assert(port==":4102")
    return {
        SetHTTPRequestRawPostBody=function(_,_,body) requests[#requests+1]=body end,
        Send=function() end -- Never reply. The original caller must continue.
    }
end
local function hero(id)
    return {
        GetPlayerID=function() return id end,
        GetActiveMode=function() return BOT_MODE_ATTACK end,
        GetHealth=function() return 400 end,
        GetMaxHealth=function() return 760 end,
        GetHealthRegen=function() return 3 end,
        GetAttackDamage=function() return 50 end,
        GetSecondsPerAttack=function() return 1 end,
        GetArmor=function() return 3 end,
        GetAttackRange=function() return 500 end,
        GetCurrentMovementSpeed=function() return 350 end,
        GetAttackTarget=function() return nil end,
        HasModifier=function() return false end,
        IsNull=function() return false end,
        IsInvulnerable=function() return false end,
        IsAlive=function() return true end,
        IsHero=function() return true end,
        CanBeSeen=function() return visible end,
        IsIllusion=function()
            if id>=5 then forbidden=forbidden+1;error("enemy IsIllusion") end
            return false
        end
    }
end
local a,b,enemy=hero(1),hero(2),hero(5)
function GetUnitList(kind)
    return kind==UNIT_LIST_ENEMY_HEROES and {enemy} or {a,b}
end
local shadow=dofile("shadow.lua")
shadow.tick(a,clock)
shadow.tick(b,clock)
shadow.tick(a,clock)
assert(#requests==2 and requests[1]:find("1 risk") and requests[2]:find("2 risk"))
local q={GetSpecialValueInt=function() return 275 end,GetLevel=function() return 1 end,
    GetCastRange=function() return 175 end}
shadow.cast(b,q,enemy,250)
assert(#requests==3 and requests[3]:find("2 cast") and requests[3]:find("275 250"))
clock,visible=5,false
shadow.tick(a,clock)
shadow.cast(b,q,enemy,250)
assert(#requests==3 and not utils.DebugMode and #errors==0 and forbidden==0)
-- A debuffed enemy with negative damage cannot offset a second visible enemy.
clock,visible=9,true
local debuffed=hero(6)
debuffed.GetAttackDamage=function() return -25 end
function GetUnitList(kind)
    return kind==UNIT_LIST_ENEMY_HEROES and {enemy,debuffed} or {a,b}
end
shadow.tick(a,clock)
assert(floorLogged and #requests==4 and #errors==0 and forbidden==0)
local tokens={}
for word in requests[4]:gmatch("%S+") do tokens[#tokens+1]=word end
assert(tonumber(tokens[9])==50 and tonumber(tokens[10])==0)
say("Shadow clocks, enemy visibility and nonblocking calls passed.")
