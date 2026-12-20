-- Private fixture. Only Axe and Bane communicate, through the match-local service.
local cfg = require(GetScriptDirectory() .. "/run_id")
local run, scoring = cfg.run, cfg.mode == "tactics"
local facts = scoring and require(GetScriptDirectory() .. "/facts")
-- Keep the experimental safety margin and respect the item's actual base range.
local blinkLimit = scoring and math.min(1050, facts.blink) or 1050
local rounds = cfg.adaptive and 7 or cfg.motion and 6 or cfg.compare and 5 or 3
local window = cfg.adaptive and 11 or cfg.compare and 9 or 6
local homes = {Vector(-1950,850,0), Vector(-2250,1350,0)}
local back = Vector(-2410,700,0)
local skills = {"bane_brain_sap", "axe_berserkers_call"}
local inbox, seq, plan = {}, 0, 0
local s = {}
local samples = {}

-- This isolated lineup creates no illusions. IsIllusion is restricted to allies.
local function target()
    for _, u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if not u:IsNull() and u:CanBeSeen() and u:IsAlive() and u:GetPlayerID() == 6
            and u:GetUnitName() == "npc_dota_hero_lycan" then return u end
    end
end

-- Bane measures only its own distance to a visible Lycan. Never bridge a gap in sight.
local function observe(b, t)
    local u = target()
    if not u then samples = {}; return end
    while #samples > 0 and t-samples[1].t > 0.32 do table.remove(samples,1) end
    samples[#samples+1] = {t=t, d=math.floor(GetUnitToUnitDistance(b,u)+0.5)}
end

local function log(event, n, value)
    local b, u = GetBot(), target()
    local id = b:GetPlayerID()
    local q, p = b:GetAbilityByName(skills[id]), b:GetLocation()
    print(string.format("MIND_PAIR %d %d %.3f %.6f %s %d %s %.1f %.1f %.1f %d %.2f %d %.2f %d",
        plan, id, DotaTime(), RealTime(), event, n or 0, value or "-", p.x, p.y,
        u and GetUnitToUnitDistance(b,u) or -1, u and u:HasModifier("modifier_axe_berserkers_call") and 1 or 0,
        q:GetCooldownTimeRemaining(), q:IsInAbilityPhase() and 1 or 0,
        id == 2 and b:GetItemInSlot(0):GetCooldownTimeRemaining() or 0, b:NumQueuedActions()))
end

local function send(event)
    seq = seq + 1
    local prefix = string.format('[1,"%s",2,%d,%d,%d,6,', run, GetBot():GetPlayerID(), seq, plan)
    local p = {prefix=prefix, plan=plan, n=seq, sent=RealTime(), event=event}
    s.pending[event] = p
    log("send", seq, event)
    local req = CreateHTTPRequest(":4101")
    local extra = ""
    if scoring and event == "ready" then
        local b = GetBot()
        local cd = b:GetAbilityByName(skills[b:GetPlayerID()]):GetCooldownTimeRemaining()
        extra = string.format(",%d,%d", math.floor(DotaTime()*1000+0.5), math.ceil(cd*1000))
        if cfg.motion and b:GetPlayerID() == 1 then
            local first, last = samples[1], samples[#samples]
            local range = math.floor(b:GetAbilityByName(skills[1]):GetCastRange())
            local span = math.floor((last.t-first.t)*1000+0.5)
            extra = extra .. string.format(",%d,%d,%d,%d", span, first.d, last.d, range)
            print(string.format("MIND_SIGHT %d %d %d %d %d %d",plan,seq,span,first.d,last.d,range))
        end
    end
    req:SetHTTPRequestRawPostBody("application/json", prefix .. '"' .. event .. '"' .. extra .. ']')
    req:Send(function(reply)
        p.body = reply and reply.Body
        inbox[#inbox+1] = p
    end)
end

local function stop(reason)
    if s.stop then return end
    s.stop = true
    local b = GetBot()
    log("stop", nil, reason)
    b:Action_ClearActions(true)
    local escape = s.jumped and homes[2] or Vector(-2580,1800,0)
    b:Action_MoveToLocation(b:GetPlayerID() == 2 and escape or back)
    if reason ~= "ordered" then send("cancel") end
end

local function usable(b, q, u)
    return u and not u:IsInvulnerable() and not u:IsMagicImmune() and q:IsFullyCastable()
        and not b:IsSilenced() and not b:IsStunned()
end

local function canFollow(b, q, u)
    return usable(b,q,u) and u:HasModifier("modifier_axe_berserkers_call")
        and GetUnitToUnitDistance(b,u) <= q:GetCastRange()
end

local function decode(p)
    for _, v in ipairs({"blink","hold","watch","ack","wait","follow","issued","stop"}) do
        if p.body == p.prefix .. '"' .. v .. '",150]' then return v end
    end
    return "invalid"
end

local function consume(b, id, q, u)
    -- Process cancellation first, including when both replies arrive on the same tick.
    for _, p in ipairs(inbox) do
        if p.plan == plan and decode(p) == "stop" then stop("ordered") end
    end
    for _, p in ipairs(inbox) do
        local v = decode(p)
        log("read", p.n, v)
        if p.plan ~= plan then
            log("prior", p.n, v)
        elseif s.pending[p.event] ~= p or v == "invalid" then
            stop("invalid")
        else
            s.pending[p.event] = nil
            if s.stop then
                if v == "follow" then
                    -- Check every local cast condition without issuing an order.
                    log("blocked", p.n, not u and "lost" or canFollow(b,q,u) and "castable" or "invalid")
                end
            elseif RealTime() - p.sent >= 0.150 then stop("expired")
            elseif cfg.adaptive and id == 2 and v == "watch" and p.event == "ready" then
                s.review = DotaTime() + 0.20
                log("watch", p.n)
            elseif scoring and id == 2 and v == "hold" and p.event == "ready" then
                if s.resume then return stop("repeated_hold") end
                s.resume = DotaTime() + 1.2
                log("hold", p.n)
            elseif id == 2 and v == "blink" and p.event == "ready" and not s.jumped then
                local dagger = b:GetItemInSlot(0)
                if not usable(b,q,u) or not dagger:IsFullyCastable() or GetUnitToUnitDistance(b,u) > blinkLimit
                    or GetUnitToUnitDistance(b,u) < 600 then return stop("invalid") end
                s.jumped, s.deadline = true, p.sent + 0.150
                log("blink", p.n)
                b:Action_UseAbilityOnLocation(dagger, u:GetLocation())
            elseif id == 1 and v == "follow" and p.event == "check" and not s.cast then
                if not canFollow(b,q,u) then return stop("invalid") end
                s.cast = true
                log("sap", p.n)
                b:Action_UseAbilityOnEntity(q, u)
            elseif not scoring and id == 2 and plan == 2 and v == "issued" then
                -- Inject a sudden retreat only once a genuine follow order is in flight.
                stop("danger")
            end
        end
    end
end

function Think()
    if s.done or GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local b, t = GetBot(), DotaTime()
    if not b or b:IsIllusion() or not b:IsAlive() then return end
    local id = b:GetPlayerID()
    if cfg.motion and id == 6 then return end
    if id == 6 then
        if not b:HasModifier("modifier_axe_berserkers_call") then
            local point = Vector(-1600,1030,0)
            if not cfg.compare and t < 50 and GetUnitToLocationDistance(b,point) > 30 then b:Action_MoveToLocation(point)
            else b:Action_ClearActions(true) end
        end
        return
    end
    if id ~= 1 and id ~= 2 then return end
    local q = b:GetAbilityByName(skills[id])
    if not s.learned then
        s.learned = true
        if q:GetLevel() == 0 then b:ActionImmediate_LevelAbility(skills[id]) end
        return
    end
    if cfg.motion and id == 1 then observe(b,t) end
    if t < 2 then return end
    if scoring and q:GetLevel() ~= 1 then error("unexpected scoring skill level") end
    local trial = math.min(rounds, math.floor((t-2)/25)+1)
    local elapsed = t - (trial-1)*25 - 2
    if trial ~= plan then
        plan, s = trial, {learned=true, pending={}}
        log("start")
    end
    if s.ended then
        if plan == rounds and elapsed > window + 1 then
            s.done = true
            if id == 2 then print(scoring and "MIND_TACTICS_END ok" or "MIND_DUO_END ok") end
        end
        return
    end
    local u = target()
    if not u then stop("lost")
    elseif cfg.adaptive and id == 2 and not s.jumped and elapsed >= 2.0 then stop("budget")
    elseif cfg.adaptive and id == 2 and not s.jumped and GetUnitToUnitDistance(b,u) < 600 then stop("close")
    elseif cfg.release and id == 2 and s.hit and not u:HasModifier("modifier_axe_berserkers_call") then
        stop("released")
    elseif cfg.motion and elapsed >= 5.6 then stop("window")
    elseif cfg.motion and id == 1 and not s.cast and GetUnitToUnitDistance(b,u) > q:GetCastRange() then
        stop("range")
    end
    consume(b,id,q,u)
    inbox = {}
    for _, p in pairs(s.pending) do
        if RealTime() - p.sent >= 0.150 then stop("timeout") end
    end
    if not s.stop then
        local taunt = u and u:HasModifier("modifier_axe_berserkers_call")
        if id == 2 then
            local dagger = b:GetItemInSlot(0)
            if not s.jumped and not s.pending.ready and usable(b,q,u) and dagger:IsFullyCastable()
                and (not s.review or t >= s.review) and (not s.resume or t >= s.resume) and GetUnitToUnitDistance(b,u) >= 600
                and GetUnitToUnitDistance(b,u) <= blinkLimit then
                send("ready")
            elseif s.jumped and not s.call and dagger:GetCooldownTimeRemaining() > 0 then
                if RealTime() >= s.deadline or not usable(b,q,u)
                    or GetUnitToUnitDistance(b,u) > q:GetSpecialValueInt("radius") then return stop("invalid") end
                s.call = true
                log("call")
                b:Action_UseAbility(q)
            elseif s.call and not s.hit and taunt and q:GetCooldownTimeRemaining() > 0
                and b:HasModifier("modifier_axe_berserkers_call_armor") then
                s.hit = true
                send("hit")
            elseif not scoring and s.hit and plan == 2 and not s.pending.status then send("status") end
        elseif scoring and not taunt and not s.cast and not s.pending.ready
            and (not cfg.motion or t-samples[1].t >= 0.20)
            and (not s.readyTime or t - s.readyTime >= 0.10)
            and GetUnitToUnitDistance(b,u) <= q:GetCastRange()
            and not b:IsSilenced() and not b:IsStunned() and not u:IsInvulnerable()
            and not u:IsMagicImmune() and b:GetMana() >= q:GetManaCost()
            and (q:IsFullyCastable() or q:GetCooldownTimeRemaining() > 0) then
            s.readyTime = t
            send("ready")
        elseif not scoring and not s.ready and usable(b,q,u) and GetUnitToUnitDistance(b,u) <= q:GetCastRange() then
            s.ready = true
            send("ready")
        elseif s.cast then
            if not s.effect and q:GetCooldownTimeRemaining() > 0 then
                s.effect = true
                send("cooldown")
            end
        elseif taunt and not s.pending.check and (not scoring or canFollow(b,q,u)) then send("check")
        elseif s.pending.check and not s.pending.status then
            if not s.last or RealTime()-s.last >= 0.016 then
                s.last = RealTime()
                send("status")
            end
        end
    end
    if cfg.adaptive and id == 2 and s.stop and not s.extended then
        local waypoint = s.jumped and homes[2] or Vector(-2580,1800,0)
        if u and GetUnitToLocationDistance(b,waypoint) < 100 and GetUnitToUnitDistance(b,u) < 500 then
            s.extended = true
            log("extend")
            b:Action_MoveToLocation(Vector(-2850,1100,0))
        end
    end
    if not s.tick or t-s.tick >= 0.10 or q:IsInAbilityPhase() ~= s.phase then
        s.tick, s.phase = t, q:IsInAbilityPhase()
        log("tick")
    end
    if elapsed >= window then
        log("end")
        s.ended = true
        if plan < rounds then
            b:Action_ClearActions(true)
            b:Action_MoveToLocation(homes[id])
        end
    end
end
