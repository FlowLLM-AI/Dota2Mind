-- Private server VM. Same fixture in all arms, no access to the chosen action.
if IsServer and IsServer() and ListenToGameEvent and not D2MCompare then
    D2MCompare = true
    -- Brain Sap remaining cooldown at start, first escape attempt (game seconds).
    local cases = {{0,1.1}, {2.3,4.5}, {2.3,1.1}, {4.5,4.5}, {1.85,1.1}}
    -- Motion cases specify initial cooldown and an optional walking destination.
    if D2MMotion then
        cases = {{0.4, -1100}, {1.80, -1100}, {2.25}, {3.75}, {2.25, -1460}, {2.25, -1100}}
    end
    if D2MAdaptive then
        cases = {{0.55, -1090}, {1.78, -1140}, {2.35}, {3.95},
                 {2.35, -1480}, {2.35, -1090}, {2.35, -1090, true}}
    end
    local units, active, events, locked = nil, 0, 0, false
    local function clock() return GameRules:GetDOTATime(false, false) end
    local function controlled() return units[6]:HasModifier("modifier_axe_berserkers_call") end
    ListenToGameEvent("game_rules_state_change", function()
        if units or GameRules:State_Get() ~= DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        units = {}
        local homes = {[1]=Vector(-1950,850,0), [2]=Vector(-2250,1350,0), [6]=Vector(-1600,1030,0)}
        for id in pairs(homes) do units[id] = PlayerResource:GetSelectedHeroEntity(id) end
        assert(units[1]:GetUnitName() == "npc_dota_hero_bane")
        local i, phase, turned = 1, "reset", false
        units[6]:SetContextThink("D2MCompare", function()
            local t = clock()
            local t0 = 2 + (i-1)*25
            if phase == "reset" and t >= t0-1 then
                if D2MMotion then homes[6] = Vector(cases[i][2] and -1900 or -1600,1030,0) end
                for id, u in pairs(units) do
                    u:Stop()
                    FindClearSpaceForUnit(u, homes[id], true)
                    u:SetForwardVector(Vector(id == 6 and -1 or 1, 0, 0))
                    u:SetHealth(u:GetMaxHealth())
                    u:SetMana(u:GetMaxMana())
                end
                local sap = assert(units[1]:FindAbilityByName("bane_brain_sap"))
                sap:EndCooldown()
                if cases[i][1] > 0 then sap:StartCooldown(cases[i][1] + t0 - t) end
                phase = "armed"
                if D2MMotion and cases[i][2] then
                    units[6]:MoveToPosition(Vector(cases[i][2],1030,0))
                    phase = "walk"
                end
            elseif phase == "walk" and t >= t0-0.50 then
                -- Align the moving start before the entire 320 ms observation window.
                local u = units[6]
                u:SetAbsOrigin(Vector(-1770,1030,u:GetAbsOrigin().z))
                phase = "armed"
            elseif phase == "armed" and t >= t0 then
                active, phase, events = i, D2MMotion and "moving" or "waiting", 0
                for id, u in pairs(units) do
                    if D2MMotion then print(string.format("MIND_LEVEL %d %d %d", i, id, u:GetLevel())) end
                    local p = u:GetAbsOrigin()
                    print(string.format("MIND_BASE %d %.3f %d %.1f %.1f %d %.1f",i,t,id,p.x,p.y,u:GetHealth(),u:GetMana()))
                end
            elseif phase == "waiting" and t >= t0+cases[i][2] then
                print(string.format("MIND_TRY %d %.3f %d",i,t,controlled() and 1 or 0))
                phase = "escaping"
            end
            if D2MAdaptive and phase == "moving" and cases[i][3] and not turned and t >= t0+0.25 then
                turned = true
                units[6]:MoveToTargetToAttack(units[2])
                print(string.format("MIND_TURN %d %.3f",i,t))
            end
            if D2MAdaptive and active > 0 then
                local p, a = units[6]:GetAbsOrigin(), units[2]:GetAbsOrigin()
                print(string.format("MIND_PATH %d %.3f %.1f %.1f %.1f %.1f", i,t,p.x,p.y,a.x,a.y))
            end
            if active > 0 and locked ~= controlled() then
                locked = controlled()
                print(string.format("MIND_LOCK %d %.3f %d",i,t,locked and 1 or 0))
            end
            if phase == "escaping" and not controlled() then
                FindClearSpaceForUnit(units[6], Vector(6000,6000,0), true)
                print(string.format("MIND_AWAY %d %.3f",i,t))
                phase = "gone"
            end
            if phase == "moving" and t >= t0+5.6 then
                units[6]:Stop()
                phase = "gone"
            end
            if phase == "gone" and t >= t0+(D2MAdaptive and 11 or 9) then
                print(string.format("MIND_CLOSE %d %.3f %d",i,t,events))
                if D2MMotion then
                    -- Park the opponent away from lane XP between observations.
                    FindClearSpaceForUnit(units[6], Vector(6000,6000,0), true)
                end
                active, i, phase = 0, i+1, "reset"
                if i > #cases then return nil end
            end
            return 0.03
        end, 0)
    end, nil)
    ListenToGameEvent("entity_hurt", function(e)
        if active == 0 then return end
        local src, dst = -1, -1
        for id, u in pairs(units) do
            if e.entindex_attacker == u:entindex() then src=id end
            if e.entindex_killed == u:entindex() then dst=id end
        end
        if dst < 0 then return end
        events = events + 1
        local skill = e.entindex_inflictor and e.entindex_inflictor > 0 and EntIndexToHScript(e.entindex_inflictor)
        print(string.format("MIND_HURT %d %.3f %d %d %s %s %d", active, clock(), src, dst,
            skill and skill:GetName() or "-", tostring(e.damage), controlled() and 1 or 0))
    end, nil)
end
