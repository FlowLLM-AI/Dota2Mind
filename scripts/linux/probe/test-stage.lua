-- Exercise the actual patched Lua functions in an aggressive run without launching Dota.
-- lua5.2 test-stage.lua /path/to/run/vscripts/bots
local root = assert(arg[1], "Supply the bots directory from an aggressive run")
local function source(file, first, last)
    local f = assert(io.open(root .. "/" .. file))
    local s=f:read('*a')
    f:close()
    local a=assert(s:find(first,1,true),first)
    local b=assert(s:find(last,a,true),last)
    return s:sub(a,b-1)
end
local cases = 0
local function check(a, b)
    assert(a==b,tostring(a).." vs "..tostring(b))
    cases=cases+1
end
-- A missing target should take the original fallback even when debug is absent.
local calls=0
local env={orig_print=function(tag) if tag=='MIND_FALLBACK traceback_unavailable' then calls=calls+1 end end,
           print=function() end,GetUnitToUnitDistance=function()return 33 end}
local dist=source("FunLib/aba_global_overrides.lua","local original_GetUnitToUnitDistance =","local originalWasRecentlyDamagedByAnyHero =")
assert(load(dist,"@distance","t",env))()
local h={GetUnitName=function()return "hero" end,GetLocation=function()return 1 end}
check(env.GetUnitToUnitDistance(nil,h),1000)
check(env.GetUnitToUnitDistance(h,nil),1000)
check(env.GetUnitToUnitDistance(h,h),33)
check(calls,2)
env.debug=debug
check(env.GetUnitToUnitDistance(h,nil),1000)
check(calls,2)
-- Simulate all three states: no information, a dangerous enemy, no enemy.
local yes=function()return true end
local no=function()return false end
local bot={WasRecentlyDamagedByAnyHero=yes,GetHealth=function()return 200 end,
           GetActualIncomingDamage=function(_,d)return d end}
local item={GetSpecialValueInt=function()return 2 end}
local enemy={HasModifier=no,IsChanneling=no,GetAttackTarget=function()return bot end,
             GetAttackDamage=function()return 200 end,GetAttackSpeed=function()return 2 end}
local choice=source("ability_item_usage_generic.lua",'X.ConsiderItemDesire["item_metamorphic_mandible"] =','X.ConsiderItemDesire["item_riftshadow_prism"] =')
local ctx={bot=bot,J={IsGoingOnSomeone=yes,IsValidHero=yes,IsSuspiciousIllusion=no},
           X={ConsiderItemDesire={}},BOT_ACTION_DESIRE_HIGH=1,BOT_ACTION_DESIRE_NONE=0,pairs=pairs}
assert(load(choice,"@item","t",ctx))()
local use=ctx.X.ConsiderItemDesire.item_metamorphic_mandible
check(use(item),0)
ctx.hNearbyEnemyHeroList={enemy}
check(use(item),0)
ctx.hNearbyEnemyHeroList={}
check(use(item),1)
-- Verify the live position is passed to the distance query on every call.
local pollen = source("ability_item_usage_generic.lua", 'X.ConsiderItemDesire["item_jidi_pollen_bag"] =',
                      'X.ConsiderItemDesire["item_metamorphic_mandible"] =')
local position = {x=100, y=0}
bot.GetLocation = function() return position end
ctx.J.GetEnemiesNearLoc = function(loc, radius)
    check(loc, position)
    check(radius, 2)
    return {enemy, enemy}
end
ctx.J.IsInTeamFight, ctx.J.CanBeAttacked, ctx.J.CanCastOnNonMagicImmune = yes, yes, yes
assert(load(pollen, "@pollen", "t", ctx))()
for i=1,2 do
    position = {x=i*200, y=1}
    local desire, target, kind = ctx.X.ConsiderItemDesire.item_jidi_pollen_bag(item)
    check(desire, 1)
    check(target, nil)
    check(kind, "none")
end
-- Keep a chosen camp if the optional risk predicate is missing.
local camp=source("mode_farm_generic.lua","if newDist + 200 < oldDist","else\n\t\t\tpreferedCamp = J.Site.GetClosestNeutralSpwan")
local cond=camp:match("if (.-) then")
local site={}
local shouldSwitch=assert(load("return not not ("..cond..")","@switch","t",{J={Site=site},newDist=100,oldDist=500}))
check(shouldSwitch(),false)
site.IsCampDangerous=yes
check(shouldSwitch(),false)
site.IsCampDangerous=no
check(shouldSwitch(),true)
-- Cover time, health and team-size thresholds.
local rallyCode=source("FunLib/aba_push.lua","local rally = gameState.currentTime","local nMaxDesire = rally")
local gs={currentTime=900,aliveAllyCount=5,aliveEnemyCount=5,teamNetworth=10000,enemyNetworth=9500}
local hp=.7
local rally=assert(load(rallyCode.."return rally","@rally","t",{gameState=gs,jmz={GetHP=function()return hp end}}))
check(rally(),false)
gs.aliveEnemyCount=4
check(rally(),true)
gs.currentTime=899
check(rally(),false)
gs.currentTime=1800
gs.aliveEnemyCount=5
check(rally(),true)
hp=.59
check(rally(),false)
hp=1
gs.aliveAllyCount=4
check(rally(),false)
print(cases.." assertions passed")
