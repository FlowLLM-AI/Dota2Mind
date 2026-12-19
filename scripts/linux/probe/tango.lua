-- The selected slot or tree may have changed since GetDesire().
function J.TryTango(bot, item, tree)
    if not item or not tree or not bot:IsAlive() or bot:HasModifier("modifier_tango_heal") then return end
    local name = item:GetName()
    if name ~= "item_tango" and name ~= "item_tango_single" then return end
    if not item:IsFullyCastable() then return end
    local now = DotaTime()
    if bot.mindTangoTree == tree and now < bot.mindTangoRetry then return end
    for _, id in pairs(bot:GetNearbyTrees(1200)) do
        if id == tree then
            -- Allow time to walk into range and consume the tree before retrying.
            local distance = GetUnitToLocationDistance(bot, GetTreeLocation(tree))
            local walk = math.max(0, distance - item:GetCastRange()) / math.max(1, bot:GetCurrentMovementSpeed())
            bot.mindTangoTree = tree
            bot.mindTangoRetry = now + math.min(2, walk) + 0.5
            bot:Action_UseAbilityOnTree(item, tree)
            return
        end
    end
end
