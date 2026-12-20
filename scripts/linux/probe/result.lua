-- Run in the server's game VM only. Never issue orders or force an outcome.
if IsServer and IsServer() and ListenToGameEvent and not D2MObserving then
    D2MObserving = true
    local function gameTime()
        return GameRules:GetDOTATime(false, false)
    end
    ListenToGameEvent("game_rules_state_change", function()
        local state = GameRules:State_Get()
        print("MIND_STATE " .. tostring(state))
        if state == DOTA_GAMERULES_STATE_POST_GAME then
            local winner = GameRules.GetGameWinner and GameRules:GetGameWinner()
            print(string.format("MIND_RESULT %s %.2f", tostring(winner), gameTime()))
        end
    end, nil)
    ListenToGameEvent("entity_killed", function(event)
        local unit = event.entindex_killed and EntIndexToHScript(event.entindex_killed)
        if not unit or unit:IsNull() or not unit.GetUnitName then return end
        local name = unit:GetUnitName()
        if name == "npc_dota_goodguys_fort" or name == "npc_dota_badguys_fort" then
            print(string.format("MIND_FORT %s %.2f", name, gameTime()))
        end
    end, nil)
    print("MIND_OBSERVER ready")
end
