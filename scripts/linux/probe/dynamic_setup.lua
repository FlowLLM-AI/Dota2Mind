-- Controlled private lobby. Only the server sets levels/gear and records actual effects.
if IsServer and IsServer() and ListenToGameEvent and not D2MDynamic then
    D2MDynamic = true
    local round, started, bane, axe, wolf = 0, {}, nil, nil, nil
    local function clock() return GameRules:GetDOTATime(false, false) end
    ListenToGameEvent("game_rules_state_change", function()
        if bane or GameRules:State_Get() ~= DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        bane = PlayerResource:GetSelectedHeroEntity(1)
        axe = PlayerResource:GetSelectedHeroEntity(2)
        wolf = PlayerResource:GetSelectedHeroEntity(6)
        assert(bane:GetUnitName()=="npc_dota_hero_bane" and axe:GetUnitName()=="npc_dota_hero_axe"
               and wolf:GetUnitName()=="npc_dota_hero_lycan")
        local call = assert(axe:FindAbilityByName("axe_berserkers_call"))
        local sap = assert(bane:FindAbilityByName("bane_brain_sap"))
        local spells = {sap, call}
        local lock, lens, core, start = false, nil, nil, nil
        wolf:SetContextThink("D2MDynamic", function()
            local t = clock()
            if round < 12 and t >= 1 + 7*round then
                round, started = round+1, {}
                for _,u in ipairs({bane,axe,wolf}) do
                    u:Stop()
                    if round==1 then
                        for _=1,24 do u:HeroLevelUp(false) end
                    end
                    u:SetHealth(u:GetMaxHealth())
                    u:SetMana(u:GetMaxMana())
                end
                if round<=2 then
                    for _,q in ipairs(spells) do q:SetLevel(round==1 and 1 or 4) end
                elseif round==3 then
                    assert(axe:FindAbilityByName("special_bonus_unique_axe_2")):SetLevel(1)
                    assert(bane:FindAbilityByName("special_bonus_unique_bane_2")):SetLevel(1)
                elseif round==4 then
                    assert(bane:FindAbilityByName("special_bonus_unique_bane_8")):SetLevel(1)
                elseif round==5 then lens=assert(bane:AddItemByName("item_aether_lens"))
                elseif round==6 then core=assert(bane:AddItemByName("item_octarine_core"))
                elseif round==7 then bane:AddItemByName("item_aghanims_shard")
                elseif round==8 then bane:AddItemByName("item_ultimate_scepter")
                elseif round==11 then
                    bane:RemoveItem(lens)
                    bane:RemoveItem(core)
                end
                for _,q in ipairs(spells) do q:EndCooldown() end
                FindClearSpaceForUnit(wolf, Vector(-1600,1030,0), true)
                FindClearSpaceForUnit(axe, Vector(-1600,round==1 and 1280 or round==12 and 1460 or 1380,0), true)
                local dist = round<4 and 500 or round==9 and 940 or round==10 and 980 or 850
                FindClearSpaceForUnit(bane, Vector(-1600-dist,1030,0), true)
                start=bane:GetAbsOrigin()
                print(string.format("MIND_DYN_SETUP %d %.3f %d %d %.1f %.1f %.1f %.1f",round,t,
                    call:GetLevel(),sap:GetLevel(),call:GetSpecialValueFor("radius"),
                    sap:GetSpecialValueFor("brain_sap_damage"),sap:GetCastRange(bane:GetAbsOrigin(),wolf),
                    sap:GetCooldown(sap:GetLevel()-1)))
            end
            if round > 0 then
                for id,q in ipairs(spells) do
                    local cd = q:GetCooldownTimeRemaining()
                    if cd>0 and not started[id] then
                        started[id] = true
                        print(string.format("MIND_DYN_CD %d %d %.3f %.3f %.1f",round,id,t,cd, (bane:GetAbsOrigin()-start):Length2D()))
                    end
                end
                if wolf:HasModifier("modifier_axe_berserkers_call") ~= lock then
                    lock = not lock
                    print(string.format("MIND_DYN_LOCK %d %.3f %d",round,t,lock and 1 or 0))
                end
            end
            if t >= 84 then
                print("MIND_DYNAMIC_END ok")
                return nil
            end
            return 0.03
        end,0)
    end,nil)
    ListenToGameEvent("entity_hurt",function(e)
        if round>0 and e.entindex_attacker==bane:entindex() and e.entindex_killed==wolf:entindex() then
            local q = e.entindex_inflictor and EntIndexToHScript(e.entindex_inflictor)
            if q and q:GetName()=="bane_brain_sap" then
                print(string.format("MIND_DYN_DAMAGE %d %.3f %s",round,clock(),tostring(e.damage)))
            end
        end
    end,nil)
end
