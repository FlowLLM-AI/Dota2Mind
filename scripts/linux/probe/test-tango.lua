-- Run from scripts/linux/probe with Lua 5.2.
J = {}
dofile("tango.lua")
local now, calls = 10, 0
function DotaTime() return now end
function GetTreeLocation(tree) return tree end
function GetUnitToLocationDistance() return 500 end

local bot = {trees = {71}, alive = true}
function bot:GetNearbyTrees() return self.trees end
function bot:GetCurrentMovementSpeed() return 300 end
function bot:IsAlive() return self.alive end
function bot:HasModifier() return self.healing end
function bot:Action_UseAbilityOnTree(_, tree)
    assert(tree == 71)
    calls = calls + 1
end
local item = {name = "item_tango", ready = true}
function item:GetName() return self.name end
function item:IsFullyCastable() return self.ready end
function item:GetCastRange() return 200 end

J.TryTango(bot, nil, 71)
J.TryTango(bot, item, 72)
item.name = "item_quelling_blade"
J.TryTango(bot, item, 71)
item.name, item.ready = "item_tango_single", false
J.TryTango(bot, item, 71)
assert(calls == 0)
item.ready = true
J.TryTango(bot, item, 71)
now = 11
J.TryTango(bot, item, 71)
assert(calls == 1)
now, bot.trees = 12, {}
J.TryTango(bot, item, 71)
bot.trees, bot.healing = {71}, true
J.TryTango(bot, item, 71)
bot.healing, bot.alive = false, false
J.TryTango(bot, item, 71)
assert(calls == 1)
bot.alive, item.name = true, "item_tango"
J.TryTango(bot, item, 71)
assert(calls == 2)
print("Tango fixtures passed.")
