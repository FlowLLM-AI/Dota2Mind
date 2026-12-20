local step = require(GetScriptDirectory() .. "/blink_trial")
function GetDesire() return 1 end
function Think()
    local b = GetBot()
    if not b or GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    if b:GetPlayerID() == 6 and b:IsAlive() and not b:HasModifier("modifier_axe_berserkers_call") then
        local point = Vector(-1600, 1030, 0)
        if GetUnitToLocationDistance(b, point) > 30 then b:Action_MoveToLocation(point)
        else b:Action_ClearActions(true) end
    end
    step("mode")
end
