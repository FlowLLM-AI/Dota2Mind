-- Test-only wrapper. Leave the upstream strategy unchanged.
local original = dofile(GetScriptDirectory() .. "/oha_ability_item_usage")
if not original or not original.AbilityUsageThink then return original end
local tick = original.AbilityUsageThink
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
    if last and t - last < 10 then return end
    last, count = t, count + 1
    local team, id, name = GetTeam(), bot:GetPlayerID(), bot:GetUnitName()
    local pos = bot:GetLocation()
    record(string.format("MIND_TICK %d %d %s %.2f %.0f %.0f", team, id, name, t, pos.x, pos.y))
    local ok, err = pcall(function()
        local msg = string.format('{"team":%d,"id":%d,"seq":%d}', team, id, count)
        local start = RealTime()
        local req = CreateHTTPRequest(":4101")
        req:SetHTTPRequestRawPostBody("application/json", msg)
        req:Send(function(reply)
            local same = reply and reply.Body == msg
            record(string.format("MIND_HTTP %d %d %s %.3f", team, id,
                same and "ok" or "bad", (RealTime() - start) * 1000))
        end)
    end)
    if not ok then record("MIND_ERROR " .. tostring(err)) end
end
original.AbilityUsageThink = AbilityUsageThink
return original
