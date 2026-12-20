-- Server-side audit only. Never passed to the bot.
if IsServer and IsServer() and not D2MAxeAudit then
    D2MAxeAudit = true
    ListenToGameEvent("game_rules_state_change", function()
        if GameRules:State_Get() == DOTA_GAMERULES_STATE_POST_GAME then
            print(string.format("AXE_SCORE %d %d %d %d", PlayerResource:GetLastHits(2),
                PlayerResource:GetKills(2), PlayerResource:GetDeaths(2), PlayerResource:GetAssists(2)))
        end
    end, nil)
end
