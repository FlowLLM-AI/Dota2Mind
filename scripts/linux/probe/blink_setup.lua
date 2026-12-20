-- Server VM: set up a private test once. No timing or enemy data sent to bots.
if IsServer and IsServer() and ListenToGameEvent and not D2MBlinkSetup then
    D2MBlinkSetup = true
    local placed = false
    ListenToGameEvent("game_rules_state_change", function()
        if placed or GameRules:State_Get() ~= DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        placed = true
        local axe = PlayerResource:GetSelectedHeroEntity(2)
        local target = PlayerResource:GetSelectedHeroEntity(6)
        assert(axe:GetUnitName() == "npc_dota_hero_axe" and target:GetUnitName() == "npc_dota_hero_lycan")
        local dagger = assert(axe:AddItemByName("item_blink"))
        FindClearSpaceForUnit(axe, Vector(-2250, 1350, 0), true)
        FindClearSpaceForUnit(target, Vector(-1600, 1030, 0), true)
        print("MIND_BLINK_SETUP 2 axe 6 lycan " .. dagger:GetAbilityName())
    end, nil)
end
