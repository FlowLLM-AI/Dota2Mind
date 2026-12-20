-- Observe from a single callback. No orders, modules or method overrides.
local last, seq, wasDead = nil, 0, false

local function nearby(bot, radius)
    local ok, units = pcall(bot.GetNearbyHeroes, bot, radius, true, BOT_MODE_NONE)
    if not ok then return "error" end
    if type(units) ~= "table" then return "nil" end
    local values = {}
    for i, u in ipairs(units) do
        if not u or u:IsNull() then values[i] = "null"
        elseif not u:CanBeSeen() then values[i] = "hidden"
        elseif not u:IsAlive() then values[i] = "dead"
        else
            local p = u:GetLocation()
            values[i] = string.format("%d:%.4f:%.4f:%.4f",
                u:GetPlayerID(), GetUnitToUnitDistance(bot, u), p.x, p.y)
        end
    end
    return #values == 0 and "-" or table.concat(values, ",")
end

function BuybackUsageThink()
    if GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local bot = GetBot()
    if not bot or bot:IsIllusion() then return end
    if not bot:IsAlive() then wasDead = true; return end
    local t = DotaTime()
    if last and t - last < 1 and not wasDead then return end
    last, seq = t, seq + 1
    local p = bot:GetLocation()
    local reverse = seq % 2 == 0
    local a = nearby(bot, reverse and 1600 or 1200)
    local b = nearby(bot, 1599)
    local c = nearby(bot, reverse and 1200 or 1600)
    local repeat1200 = nearby(bot, 1200)
    print(string.format("MIND_NATIVE %d %d %s %d %.3f %.4f %.4f %d %s %s %s %s",
        GetTeam(), bot:GetPlayerID(), bot:GetUnitName(), seq, t, p.x, p.y,
        wasDead and 1 or 0, reverse and c or a, b, reverse and a or c, repeat1200))
    wasDead = false
end
