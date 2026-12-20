-- Server-only fixture and independent damage witness. No connection to the bots.
if IsServer and IsServer() and ListenToGameEvent and not D2MDuoSetup then
    D2MDuoSetup = true
    local bane, target
    ListenToGameEvent("game_rules_state_change", function()
        if bane or GameRules:State_Get() ~= DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        bane = PlayerResource:GetSelectedHeroEntity(1)
        target = PlayerResource:GetSelectedHeroEntity(6)
        assert(bane:GetUnitName() == "npc_dota_hero_bane")
        FindClearSpaceForUnit(bane, Vector(-1950, 850, 0), true)
        print("MIND_DUO_SETUP 1 bane")
        -- In the third trial remove the target after Call, while a reply is in flight.
        local since
        target:SetContextThink("D2MLost", function()
            local t = GameRules:GetDOTATime(false, false)
            if t > 50 and target:HasModifier("modifier_axe_berserkers_call") then
                since = since or t
                if t - since >= 0.34 then
                    FindClearSpaceForUnit(target, Vector(6000, 6000, 0), true)
                    print(string.format("MIND_DUO_LOST %.3f", t))
                    return nil
                end
            end
            return 0.03
        end, 0)
    end, nil)
    ListenToGameEvent("entity_hurt", function(e)
        if bane and e.entindex_attacker == bane:entindex() and e.entindex_killed == target:entindex() then
            local skill = e.entindex_inflictor and EntIndexToHScript(e.entindex_inflictor)
            print(string.format("MIND_DUO_DAMAGE %.3f %s %s %d", GameRules:GetDOTATime(false, false),
                skill and skill:GetName() or "-", tostring(e.damage),
                target:HasModifier("modifier_axe_berserkers_call") and 1 or 0))
        end
    end, nil)
end
