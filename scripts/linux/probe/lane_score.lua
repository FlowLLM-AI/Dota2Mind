
-- Only appended for the short lane experiment. Server samples never reach the bot.
if IsServer and IsServer() and not D2MLaneAudit then
    D2MLaneAudit=true
    local started=false
    ListenToGameEvent("game_rules_state_change",function()
        if started or GameRules:State_Get()~=DOTA_GAMERULES_STATE_GAME_IN_PROGRESS then return end
        started=true
        local axe=PlayerResource:GetSelectedHeroEntity(2)
        assert(axe:GetUnitName()=="npc_dota_hero_axe")
        local mark=300
        axe:SetContextThink("D2MLaneAudit",function()
            local time=GameRules:GetDOTATime(false,false)
            if time>=mark then
                print(string.format("MIND_LANE %d %.3f %d %d %d %d %d",mark,time,
                    PlayerResource:GetLastHits(2),PlayerResource:GetKills(2),
                    PlayerResource:GetDeaths(2),PlayerResource:GetAssists(2),axe:GetLevel()))
                mark=mark+300
                if mark>900 then return nil end
            end
            return 0.2
        end,0.2)
    end,nil)
end
