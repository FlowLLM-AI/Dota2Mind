-- Server only. Link damage to actual player hero entities, excluding summons and copies.
if IsServer and IsServer() and ListenToGameEvent and not D2MShadow then
    D2MShadow=true
    local ids={}
    local function time() return GameRules:GetDOTATime(false,false) end
    ListenToGameEvent("game_rules_state_change",function()
        if GameRules:State_Get()~=DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        for id=0,9 do
            local hero=PlayerResource:GetSelectedHeroEntity(id)
            ids[hero:entindex()]=id
            print(string.format("MIND_SH_HERO %d %s",id,hero:GetUnitName()))
        end
    end,nil)
    ListenToGameEvent("entity_hurt",function(e)
        local a,b=ids[e.entindex_attacker],ids[e.entindex_killed]
        if not a or not b or (a<5)==(b<5) then return end
        local u=EntIndexToHScript(e.entindex_killed)
        local q=e.entindex_inflictor and e.entindex_inflictor>0 and EntIndexToHScript(e.entindex_inflictor)
        local name=q and not q:IsNull() and q:GetName() or "-"
        print(string.format("MIND_SH_HIT %.3f %d %d %s %s %d",time(),a,b,name,tostring(e.damage),u:GetHealth()))
    end,nil)
    ListenToGameEvent("entity_killed",function(e)
        local b=ids[e.entindex_killed]
        if b then print(string.format("MIND_SH_DEATH %.3f %d %d",time(),ids[e.entindex_attacker] or -1,b)) end
    end,nil)
end
