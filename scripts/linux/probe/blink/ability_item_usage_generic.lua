local step = require(GetScriptDirectory() .. "/blink_trial")
function AbilityLevelUpThink()
    local bot = GetBot()
    if bot and bot:GetPlayerID() == 2 and bot:GetAbilityPoints() > 0
        and bot:GetAbilityByName("axe_berserkers_call"):GetLevel() == 0 then
        bot:ActionImmediate_LevelAbility("axe_berserkers_call")
    end
end
function ItemUsageThink() step("item") end
function AbilityUsageThink() step("ability") end
