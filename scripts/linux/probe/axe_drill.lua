-- Isolated server fixture. Only the production hero script may issue Axe orders.
if IsServer and IsServer() and not D2MAxeDrill then
    D2MAxeDrill=true
    local axe,wolf,called,reflected,bladeHit
    local function time() return GameRules:GetDOTATime(false,false) end
    ListenToGameEvent("game_rules_state_change",function()
        if axe or GameRules:State_Get()~=DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        axe=PlayerResource:GetSelectedHeroEntity(2)
        wolf=PlayerResource:GetSelectedHeroEntity(6)
        local ally=PlayerResource:GetSelectedHeroEntity(1)
        assert(axe:GetUnitName()=="npc_dota_hero_axe" and wolf:GetUnitName()=="npc_dota_hero_lycan")
        axe:FindAbilityByName("axe_berserkers_call"):SetLevel(1)
        axe:FindAbilityByName("axe_culling_blade"):SetLevel(1)
        assert(axe:AddItemByName("item_blink"))
        assert(axe:AddItemByName("item_blade_mail"))
        FindClearSpaceForUnit(ally,Vector(-1950,850,0),true)
        FindClearSpaceForUnit(wolf,Vector(-1600,1030,0),true)
        FindClearSpaceForUnit(axe,Vector(-2250,1350,0),true)
        print("MIND_DRILL setup")
        local ready
        axe:SetContextThink("Witness",function()
            local t=time()
            if not called and wolf:HasModifier("modifier_axe_berserkers_call") then
                called=true
                print(string.format("MIND_DRILL taunted %.3f",t))
            end
            if not reflected and axe:HasModifier("modifier_item_blade_mail_reflect") then
                reflected=true
                print(string.format("MIND_DRILL reflecting %.3f",t))
            end
            if called and reflected and not ready and wolf:IsAlive() then
                ready=true
                axe:SetMana(axe:GetMaxMana())
                wolf:SetHealth(245)
                print(string.format("MIND_DRILL threshold %.3f",t))
            end
            if bladeHit and not wolf:IsAlive() then
                print("MIND_AXE_DRILL_END ok")
                return nil
            end
            if t>16 then print("MIND_AXE_DRILL_END timeout"); return nil end
            return 0.03
        end,0)
    end,nil)
    ListenToGameEvent("entity_hurt",function(e)
        if not wolf or e.entindex_attacker~=axe:entindex() or e.entindex_killed~=wolf:entindex() then return end
        local a=e.entindex_inflictor and e.entindex_inflictor>0 and EntIndexToHScript(e.entindex_inflictor)
        if a and a:GetName()=="axe_culling_blade" then
            bladeHit=true
            print(string.format("MIND_DRILL blade %.3f",time()))
        end
    end,nil)
end
