-- Isolated server witness. Never read the bot's forecast. Both spells are real casts.
if IsServer and IsServer() and ListenToGameEvent and not D2MComboStarted then
    D2MComboStarted=true
    local bane,axe,wolf,sap,blade
    local stage,hits=0,0
    local lastHP,lastT,lastGrave=0,0,0
    local function clock() return GameRules:GetDOTATime(false,false) end
    local function protected() return wolf:HasModifier("modifier_dazzle_shallow_grave") and 1 or 0 end
    local function cast(first)
        local useSap=(D2MCombo=="sap-first")==first
        local caster,spell=useSap and bane or axe,useSap and sap or blade
        print(string.format("MIND_CAST %.3f %s %d %d %.5f",clock(),spell:GetName(),wolf:GetHealth(),protected(),wolf:GetHealthRegen()))
        caster:CastAbilityOnTarget(wolf,spell,useSap and 1 or 2)
    end
    ListenToGameEvent("game_rules_state_change",function()
        if bane or GameRules:State_Get()~=DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        bane=PlayerResource:GetSelectedHeroEntity(1)
        axe=PlayerResource:GetSelectedHeroEntity(2)
        wolf=PlayerResource:GetSelectedHeroEntity(6)
        sap=assert(bane:FindAbilityByName("bane_brain_sap"))
        blade=assert(axe:FindAbilityByName("axe_culling_blade"))
        local grave=assert(wolf:AddAbility("dazzle_shallow_grave"))
        grave:SetLevel(4)
        sap:SetLevel(1)
        blade:SetLevel(1)
        bane:SetContextThink("Combo",function()
            local t=clock()
            if stage==0 and t>=1 then
                for _,unit in ipairs({bane,axe,wolf}) do
                    unit:Stop()
                    unit:SetMana(unit:GetMaxMana())
                end
                FindClearSpaceForUnit(wolf,Vector(-1600,1030,0),true)
                FindClearSpaceForUnit(axe,Vector(-1720,1030,0),true)
                FindClearSpaceForUnit(bane,Vector(-2000,1030,0),true)
                stage=-1
            end
            -- Wait outside the fountain for the temporary regeneration buff to end.
            if stage==-1 and t>=9 then
                wolf:AddNewModifier(wolf,grave,"modifier_dazzle_shallow_grave",
                    {duration=D2MCombo=="expire" and 3.35 or 5})
                print(string.format("MIND_SETUP %.3f %s %.5f %d %d %d",t,D2MCombo,wolf:GetHealthRegen(),
                    wolf:GetMaxHealth(),sap:GetLevel(),blade:GetLevel()))
                stage=1
            end
            -- Hold the initial condition only through the first windup.
            if stage>0 and hits==0 and wolf:IsAlive() then wolf:SetHealth(350) end
            if stage>0 then lastHP,lastT,lastGrave=wolf:GetHealth(),t,protected() end
            if stage==1 and t>=11.5 then cast(true); stage=2 end
            if stage==2 and t>=12.7 then cast(false); stage=3 end
            if stage==3 and t>=13.6 then
                print(string.format("MIND_FINAL %.3f %d %d %.3f %.3f",t,wolf:IsAlive() and 1 or 0,
                    wolf:GetHealth(),sap:GetCooldownTimeRemaining(),blade:GetCooldownTimeRemaining()))
                print("MIND_COMBO_END ok")
                return nil
            end
            return 0.03
        end,0)
    end,nil)
    ListenToGameEvent("entity_hurt",function(e)
        if not wolf or stage<=0 or e.entindex_killed~=wolf:entindex() then return end
        hits=hits+1
        local a=e.entindex_inflictor and e.entindex_inflictor>0 and EntIndexToHScript(e.entindex_inflictor)
        print(string.format("MIND_IMPACT %.3f %s %s %d %d %.3f %d %d",clock(),a and a:GetName() or "-",
            tostring(e.damage),wolf:GetHealth(),protected(),lastT,lastHP,lastGrave))
    end,nil)
end
