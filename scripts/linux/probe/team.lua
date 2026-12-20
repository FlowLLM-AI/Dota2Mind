-- Read-only team coordination probe. Never issue a game order.
local cfg = require(GetScriptDirectory() .. "/team_config")
local start, pending, done
local slot, seq = -1, 0

function BuybackUsageThink()
    if done or GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local bot = GetBot()
    if not bot or bot:IsIllusion() then return end
    local team, id = GetTeam(), bot:GetPlayerID()
    local now = RealTime()
    if not start then
        start = now
        print(string.format("MIND_TEAM_START %d %d %s %.6f", team, id, bot:GetUnitName(), start))
    end
    if pending then
        local p = pending
        if p.body then
            local header = string.format('[1,"%s",%d,%d,%d,', cfg.run, team, id, p.seq)
            local rev, issued, oldest, mask, leader, x, y = p.body:sub(#header + 1):match(
                "^(%d+),(%d+),(%d+),(%d+),(-?%d+),(-?%d+),(-?%d+)%]$")
            if not rev or p.body:sub(1, #header) ~= header then
                print("MIND_ERROR team response")
            else
                local fresh = now - p.sent < 0.15 and now * 1000 - tonumber(oldest) < 500
                print(string.format("MIND_TR %d %d %d %.6f %s %s %s %s %s %s %s %d",
                    team, id, p.seq, now, rev, issued, oldest, mask, leader, x, y, fresh and 1 or 0))
            end
            pending = nil
        elseif now - p.sent >= 1 then
            print("MIND_ERROR team timeout")
            pending = nil
        else
            return
        end
    end
    if now - start >= cfg.seconds then
        done = true
        print(string.format("MIND_TEAM_END %d %d %d %.6f", team, id, seq, now))
        return
    end
    -- Coalesce missed slots. Never try to catch up by sending a burst.
    local nextSlot = math.floor((now - start) * cfg.hz)
    if nextSlot <= slot then return end
    slot, seq = nextSlot, seq + 1
    local alive = bot:IsAlive()
    local pos = alive and bot:GetLocation()
    local x, y = pos and math.floor(pos.x) or 0, pos and math.floor(pos.y) or 0
    local ms = math.floor(now * 1000)
    local body = string.format('[1,"%s",%d,%d,%d,%d,%d,%d,%d]',
        cfg.run, team, id, seq, ms, alive and 1 or 0, x, y)
    local p = {seq=seq, sent=now}
    pending = p
    print(string.format("MIND_TS %d %d %d %.6f %d %d %d %d %.3f",
        team, id, seq, now, ms, alive and 1 or 0, x, y, DotaTime()))
    local req = CreateHTTPRequest(":4101")
    req:SetHTTPRequestRawPostBody("application/json", body)
    req:Send(function(reply)
        p.body = reply and reply.Body or ""
    end)
end
