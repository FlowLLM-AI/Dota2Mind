-- Only installed in the growth drill. Grant resources, never items or abilities.
if IsServer and IsServer() and not D2MAxeGrowth then
    D2MAxeGrowth=true
    local axe
    ListenToGameEvent("game_rules_state_change",function()
        if axe or GameRules:State_Get()~=DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        axe=PlayerResource:GetSelectedHeroEntity(2)
        assert(axe:GetUnitName()=="npc_dota_hero_axe")
        axe:HeroLevelUp(false)
        PlayerResource:SetGold(2,24000,true)
        print("MIND_GROW setup")
        axe:SetContextThink("GrowthWitness",function()
            local t=GameRules:GetDOTATime(false,false)
            local talents,gear={},{}
            for i=0,axe:GetAbilityCount()-1 do
                local a=axe:GetAbilityByIndex(i)
                if a and a:GetLevel()>0 and a:GetAbilityName():match("^special_bonus_")
                    and a:GetAbilityName()~="special_bonus_attributes" then
                    talents[#talents+1]=a:GetAbilityName()
                end
            end
            for i=0,5 do
                local item=axe:GetItemInSlot(i)
                if item then gear[#gear+1]=item:GetAbilityName() end
            end
            local call=axe:FindAbilityByName("axe_berserkers_call")
            print(string.format("MIND_GROW state %.2f %d %d %d %d %s %s",t,axe:GetLevel(),
                axe:GetGold(),axe:GetAbilityPoints(),call:GetSpecialValueFor("radius"),
                #talents>0 and table.concat(talents,",") or "-",#gear>0 and table.concat(gear,",") or "-"))
            if axe:GetLevel()<25 and t>=1.5*(axe:GetLevel()-1) then
                axe:HeroLevelUp(false)
            elseif #talents==4 and #gear==6 and axe:GetAbilityPoints()==0
                and table.concat(gear,","):find("item_basher",1,true) then
                print("MIND_AXE_DRILL_END ok")
                return nil
            end
            if t>55 then print("MIND_AXE_DRILL_END timeout"); return nil end
            return 0.5
        end,0)
    end,nil)
end
