-- Isolated Axe decision probe. HTTP callbacks only append to the inbox.
local run = require(GetScriptDirectory() .. "/run_id")
local cases = {"duplicate", "expired", "reorder", "revoked", "offline", "recovery"}
local home, back = Vector(-2250, 1350, 0), Vector(-2580, 1800, 0)
local ttl = 0.150
local s = {id=1, phase="reset"}
local inbox = {}

local function target()
    for _, u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if u and not u:IsNull() and u:CanBeSeen() and u:IsAlive()
            and u:GetPlayerID() == 6 and u:GetUnitName() == "npc_dota_hero_lycan" then return u end
    end
end

local function finish(reason)
    s.phase = "done"
    print("MIND_DECISION_END " .. reason)
end

local function log(event, seq, intent, age)
    local b = GetBot()
    local p, u = b:GetLocation(), target()
    local q = b:GetAbilityByName("axe_berserkers_call")
    print(string.format("MIND_D %d %s %s %d %s %.3f %.6f %.2f %.1f %.1f %.1f %.2f %.2f %d %d %d %d",
        s.id, cases[s.id], event, seq or 0, intent or "-", DotaTime(), RealTime(), age or -1,
        p.x, p.y, u and GetUnitToUnitDistance(b, u) or -1, b:GetItemInSlot(0):GetCooldownTimeRemaining(),
        q:GetCooldownTimeRemaining(), q:IsInAbilityPhase() and 1 or 0,
        b:HasModifier("modifier_axe_berserkers_call_armor") and 1 or 0,
        u and u:HasModifier("modifier_axe_berserkers_call") and 1 or 0, b:NumQueuedActions()))
end

local function request(b, q, dagger, u, seq, danger)
    local prefix = string.format('[1,"%s",%d,%d,%d,%d,6,', run, GetTeam(), b:GetPlayerID(), seq, s.id)
    local body = prefix .. string.format("%d,%d,%d,%d]", math.floor(GetUnitToUnitDistance(b,u)),
        dagger:IsFullyCastable() and 1 or 0, q:IsFullyCastable() and 1 or 0, danger and 1 or 0)
    local plan, sent = s.id, RealTime()
    -- A retry cannot extend the deadline of the original request.
    if s.latest == seq then sent = s.sent end
    s.latest, s.sent, s.deadline = seq, sent, sent + ttl
    log("send", seq, danger and "danger" or "safe", 0)
    local function receive(reply)
        inbox[#inbox+1] = {plan=plan, seq=seq, prefix=prefix, sent=sent, body=reply and reply.Body}
    end
    local ok = pcall(function()
        local req = CreateHTTPRequest(":4101")
        req:SetHTTPRequestRawPostBody("application/json", body)
        req:Send(receive)
    end)
    if not ok then receive(nil) end
end

local function retreat(b, reason)
    if s.revoked then return end
    s.revoked, s.phase = true, "retreat"
    log(reason, s.latest)
    b:Action_ClearActions(true)
    b:Action_MoveToLocation(s.jumped and home or back)
    log("escape", s.latest)
end

local function consume(b, message)
    local seq = message.seq
    local age = RealTime() - message.sent
    local intent = "bad"
    for _, name in ipairs({"initiate", "hold", "retreat"}) do
        if message.body == message.prefix .. '"' .. name .. '",150]' then intent = name end
    end
    local function record(event) log(event, seq, intent, age * 1000) end
    if message.plan ~= s.id then return record("prior") end
    if intent == "bad" then
        record("transport")
        if not s.accepted and seq == s.latest then retreat(b, "fallback") end
    elseif seq < s.latest then record("older")
    elseif s.accepted == seq then record("duplicate")
    elseif age >= ttl then
        record("expired")
        if not s.accepted then retreat(b, "timeout") end
    elseif s.revoked then record("revoked")
    elseif s.accepted then record("same_plan")
    else
        s.accepted, s.expires = seq, message.sent + ttl
        record("accepted")
        if intent == "initiate" then s.phase = "armed"
        else retreat(b, "ordered") end
    end
end

local function step(source)
    if source ~= "ability" or s.phase == "done" or GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local b = GetBot()
    if not b or b:GetPlayerID() ~= 2 or b:IsIllusion() then return end
    local t, now = DotaTime(), RealTime()
    local q = b:GetAbilityByName("axe_berserkers_call")
    local dagger = b:GetItemInSlot(0)
    if not b:IsAlive() or not q then return finish("actor") end
    if s.phase == "reset" then
        b:Action_ClearActions(true)
        b:Action_MoveToLocation(home)
        s.phase, s.since = "ready", t
        return
    end
    local u = target()
    local name = cases[s.id]
    if s.phase == "ready" then
        if t - s.since > 38 then return finish("not_ready_" .. name) end
        if t < 1 or not dagger or dagger:GetName() ~= "item_blink" or not dagger:IsFullyCastable()
            or not q:IsFullyCastable() or q:GetLevel() ~= 1 or not u or u:IsInvulnerable()
            or GetUnitToLocationDistance(b, home) > 100 then return end
        local d = GetUnitToUnitDistance(b, u)
        if d < 600 or d > 1050 then return end
        s.phase, s.start, s.real = "waiting", t, now
        log("start")
        if name == "duplicate" then
            request(b, q, dagger, u, 1)
            request(b, q, dagger, u, 1)
        elseif name == "expired" then request(b, q, dagger, u, 2)
        elseif name == "reorder" then
            request(b, q, dagger, u, 3)
            request(b, q, dagger, u, 4, true)
        elseif name == "revoked" then
            request(b, q, dagger, u, 5)
        elseif name == "offline" then request(b, q, dagger, u, 7)
        else request(b, q, dagger, u, 8) end
        return
    end
    if not dagger or dagger:GetName() ~= "item_blink" then return finish("item") end
    for _, message in ipairs(inbox) do consume(b, message) end
    inbox = {}
    if s.phase == "waiting" and now >= s.deadline then
        retreat(b, "timeout")
    elseif s.phase == "armed" then
        if RealTime() >= s.expires or not u or u:IsInvulnerable() or not dagger:IsFullyCastable()
            or b:IsStunned() or b:IsSilenced() or not q:IsFullyCastable()
            or GetUnitToUnitDistance(b, u) < 600 or GetUnitToUnitDistance(b, u) > 1050 then
            retreat(b, "invalid")
        else
            -- Request a refresh with the same ready target before jumping.
            if name == "revoked" then request(b, q, dagger, u, 6) end
            s.phase = "jump"
            log("blink", s.accepted)
            b:Action_UseAbilityOnLocation(dagger, u:GetLocation())
        end
    elseif s.phase == "jump" and dagger:GetCooldownTimeRemaining() > 0
        and GetUnitToLocationDistance(b, home) > 500 then
        s.phase, s.jumped = "landed", true
        log("landed", s.accepted)
        if name == "revoked" then
            retreat(b, "emergency")
        end
    elseif s.phase == "landed" then
        if RealTime() >= s.expires or not u or u:IsInvulnerable() or not q:IsFullyCastable() or b:IsStunned()
            or b:IsSilenced() or GetUnitToUnitDistance(b, u) > q:GetSpecialValueInt("radius") then
            retreat(b, "invalid")
        else
            s.phase = "cast"
            log("call", s.accepted)
            b:Action_UseAbility(q)
        end
    end
    if t - (s.last or -1) >= 0.1 or s.windup ~= q:IsInAbilityPhase()
        or s.cool ~= (q:GetCooldownTimeRemaining() > 0) then
        s.last, s.windup, s.cool = t, q:IsInAbilityPhase(), q:GetCooldownTimeRemaining() > 0
        log("tick")
    end
    local minReal = name == "offline" and 0.75 or name == "expired" and 0.55 or 0.20
    if t - s.start >= 6 and now - s.real >= minReal then
        log("end")
        if s.id == #cases then finish("ok")
        else s = {id=s.id+1, phase="reset"} end
    end
end

return step
