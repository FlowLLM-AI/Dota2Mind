-- Inserted in the original generic script before its final return.
local tick = X.AbilityUsageThink
local utils = require(GetScriptDirectory() .. "/FunLib/utils")
local function record(msg)
    local previous = utils.DebugMode
    utils.DebugMode = true
    print(msg)
    utils.DebugMode = previous
end
local last, count = nil, 0
function AbilityUsageThink()
    tick()
    local bot = GetBot()
    if not bot or not bot:IsAlive() or bot:IsIllusion() then return end
    local t = DotaTime()
    if last and t >= last and t - last < 10 then return end
    last, count = t, count + 1
    local team, id, name = GetTeam(), bot:GetPlayerID(), bot:GetUnitName()
    local pos = bot:GetLocation()
    local seq = count
    if bot.mindPollenChecked and not bot.mindPollenLogged then
        record(string.format("MIND_POLLEN %d %d %.2f", team, id, t))
        bot.mindPollenLogged = true
    end
    if bot.mindRallyAt and t - bot.mindRallyAt <= 10 then
        local mode = bot:GetActiveMode()
        local pushing = mode == BOT_MODE_PUSH_TOWER_TOP or mode == BOT_MODE_PUSH_TOWER_MID or mode == BOT_MODE_PUSH_TOWER_BOT
        record(string.format("MIND_RALLY %d %d %.2f %d", team, id, t, pushing and 1 or 0))
    end
    record(string.format("MIND_TICK %d %d %s %.2f %.0f %.0f %d %.4f", team, id, name, t, pos.x, pos.y, seq, RealTime()))
    local ok, err = pcall(function()
        local msg = string.format('{"team":%d,"id":%d,"seq":%d}', team, id, seq)
        local start = RealTime()
        local req = CreateHTTPRequest(":4101")
        req:SetHTTPRequestRawPostBody("application/json", msg)
        req:Send(function(reply)
            local same = reply and reply.Body == msg
            record(string.format("MIND_HTTP %d %d %s %.3f %d", team, id,
                same and "ok" or "bad", (RealTime() - start) * 1000, seq))
        end)
    end)
    if not ok then record("MIND_ERROR " .. tostring(err)) end
end
X.AbilityUsageThink = AbilityUsageThink
