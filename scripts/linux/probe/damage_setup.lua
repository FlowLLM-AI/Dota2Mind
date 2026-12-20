-- Private server fixture. Each row starts with a fresh target and ends before the next reset.
if IsServer and IsServer() and ListenToGameEvent and not D2MDamage then
    D2MDamage = true
    local bane, axe, wolf, sap, blade, grave, kaya, pipe
    local round, phase, resolved = 0, "reset", false
    local function clock() return GameRules:GetDOTATime(false,false) end
    local function status()
        return wolf:HasModifier("modifier_dazzle_shallow_grave") and 1 or 0,
            wolf:HasModifier("modifier_item_pipe_barrier") and 1 or 0
    end
    local function pulse(kind, raw)
        local before = wolf:GetHealth()
        local amount = ApplyDamage({victim=wolf, attacker=bane, damage=raw, damage_type=kind, ability=sap})
        print(string.format("MIND_HIT %d %.3f %d %d %d %.5f %d",round,clock(),kind,raw,before,amount,wolf:GetHealth()))
    end
    ListenToGameEvent("game_rules_state_change",function()
        if bane or GameRules:State_Get() ~= DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        bane=PlayerResource:GetSelectedHeroEntity(1)
        axe=PlayerResource:GetSelectedHeroEntity(2)
        wolf=PlayerResource:GetSelectedHeroEntity(6)
        sap=assert(bane:FindAbilityByName("bane_brain_sap"))
        blade=assert(axe:FindAbilityByName("axe_culling_blade"))
        grave=assert(wolf:AddAbility("dazzle_shallow_grave"))
        grave:SetLevel(4)
        sap:SetLevel(4)
        blade:SetLevel(1)
        local function reset(i)
            resolved=false
            assert(wolf:IsAlive())
            for _,u in ipairs({bane,axe,wolf}) do
                u:Stop()
                u:SetMana(u:GetMaxMana())
                u:SetHealth(u:GetMaxHealth())
            end
            FindClearSpaceForUnit(wolf,Vector(-1600,1030,0),true)
            FindClearSpaceForUnit(axe,Vector(-1720,1030,0),true)
            FindClearSpaceForUnit(bane,Vector(-2000,1030,0),true)
            wolf:RemoveModifierByName("modifier_dazzle_shallow_grave")
            wolf:RemoveModifierByName("modifier_item_pipe_barrier")
            blade:EndCooldown()
            -- Regeneration can cross an integer boundary between the last think and impact.
            if i==8 then
                wolf:SetBaseHealthRegen(0)
                wolf:SetBaseStrength(0)
                -- Keep enough HP for both thresholds without restoring strength-based regen.
                assert(wolf:AddItemByName("item_vitality_booster"))
                wolf:CalculateStatBonus(true)
            end
            wolf:SetPhysicalArmorBaseValue(i==2 and 12 or i==3 and -12 or 0)
            wolf:SetBaseMagicalResistanceValue(i==4 and 50 or 25)
            if i==5 then kaya=assert(bane:AddItemByName("item_kaya")) end
            if i==6 then
                bane:RemoveItem(kaya)
                pipe=assert(wolf:AddItemByName("item_pipe"))
                wolf:CastAbilityNoTarget(pipe,6)
            end
            if i==7 then wolf:RemoveItem(pipe) end
            if i==7 or i==9 or (i==10 and D2MGrave) then
                wolf:AddNewModifier(wolf,grave,"modifier_dazzle_shallow_grave",{duration=5})
            end
        end
        local hp={ [7]=200, [8]=276, [9]=276, [10]=275 }
        bane:SetContextThink("D2MDamage",function()
            local t=clock()
            if phase=="reset" and t>=1+6*round then
                round=round+1
                reset(round)
                phase="observe"
            end
            local t0=1+6*(round-1)
            -- Clamp the boundary through the windup, never after the first damage event.
            if hp[round] and not resolved and wolf:IsAlive() then wolf:SetHealth(hp[round]) end
            if phase=="observe" and t>=t0+2.5 then
                local g,p=status()
                print(string.format("MIND_DEF %d %.3f %d %.5f %.5f %d %d",round,t,wolf:GetHealth(),
                    wolf:GetPhysicalArmorValue(false),wolf:GetBaseMagicalResistanceValue(),g,p))
                if round<=5 then
                    -- Repeated physical hits distinguish the two observed block outcomes.
                    for _=1,8 do
                        wolf:SetHealth(wolf:GetMaxHealth())
                        pulse(DAMAGE_TYPE_PHYSICAL,300)
                    end
                    for _,kind in ipairs({DAMAGE_TYPE_MAGICAL,DAMAGE_TYPE_PURE}) do
                        wolf:SetHealth(wolf:GetMaxHealth())
                        pulse(kind,300)
                    end
                elseif round==6 then
                    pulse(DAMAGE_TYPE_MAGICAL,300)
                    pulse(DAMAGE_TYPE_MAGICAL,600)
                elseif round==7 then
                    pulse(DAMAGE_TYPE_PURE,300)
                else
                    assert(wolf:GetHealthRegen()==0 and wolf:GetMaxHealth()>=300)
                    print(string.format("MIND_REGEN %d %.5f %d",round,wolf:GetHealthRegen(),wolf:GetMaxHealth()))
                    axe:CastAbilityOnTarget(wolf,blade,2)
                end
                phase="settle"
            end
            if phase=="settle" and t>=t0+3.5 then
                print(string.format("MIND_RESULT %d %.3f %d %d %.3f",round,t,wolf:IsAlive() and 1 or 0,
                    wolf:GetHealth(),blade:GetCooldownTimeRemaining()))
                if round==10 then print("MIND_DAMAGE_END ok"); return nil end
                phase="reset"
            end
            return 0.03
        end,0)
    end,nil)
    ListenToGameEvent("entity_hurt",function(e)
        if round==0 or e.entindex_killed~=wolf:entindex() then return end
        resolved=true
        local ability=e.entindex_inflictor and e.entindex_inflictor>0 and EntIndexToHScript(e.entindex_inflictor)
        print(string.format("MIND_DAMAGE_EVENT %d %.3f %s %s %d",round,clock(),
            ability and ability:GetName() or "-",tostring(e.damage),wolf:GetHealth()))
    end,nil)
end
