-- Local-only scenario driver. Dota owns callback order. Only the ability
-- callback can submit orders, except for the deliberately unsafe control.
local cases = {"before", "landed", "windup", "hit", "late", "unsafe"}
local home = Vector(-2250, 1350, 0)
local back = Vector(-2580, 1800, 0)
-- This fixed lineup has one Lycan and no illusions. IsIllusion is ally-only.
local function enemy()
    for _, u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if u and not u:IsNull() and u:CanBeSeen() and u:IsAlive()
            and u:GetPlayerID() == 6 and u:GetUnitName() == "npc_dota_hero_lycan" then return u end
    end
end

local function finish(s, reason)
    s.phase = "done"
    print("MIND_BLINK_END " .. reason)
end

-- Compare the local list to independently measured distance after landing.
local function nearby(b, q)
    local units = b:GetNearbyHeroes(q:GetSpecialValueInt("radius"), true, BOT_MODE_NONE)
    if not units then return -1 end
    for _, u in ipairs(units) do
        if u and not u:IsNull() and u:CanBeSeen() and u:IsAlive()
            and u:GetPlayerID() == 6 and u:GetUnitName() == "npc_dota_hero_lycan" then return 1 end
    end
    return 0
end

local function log(s, source, event)
    local b = GetBot()
    local p = b:GetLocation()
    local u = enemy()
    local q = b:GetAbilityByName("axe_berserkers_call")
    local dagger = b:GetItemInSlot(0)
    print(string.format("MIND_B %d %s %s %s %.3f %.1f %.1f %.1f %.2f %.2f %d %d %d %d %d %d",
        s.id, cases[s.id], source, event, DotaTime(), p.x, p.y,
        u and GetUnitToUnitDistance(b, u) or -1, dagger:GetCooldownTimeRemaining(),
        q:GetCooldownTimeRemaining(), q:IsInAbilityPhase() and 1 or 0,
        b:HasModifier("modifier_axe_berserkers_call_armor") and 1 or 0,
        u and u:HasModifier("modifier_axe_berserkers_call") and 1 or 0, b:NumQueuedActions(), nearby(b, q), q:GetSpecialValueInt("radius")))
end

-- Every order competes for the same plan. Passing a closure delays the
-- engine call until ownership, cancellation and duplicate checks succeed.
local function submit(s, source, id, action, send)
    if id ~= s.id then
        log(s, source, "reject_previous")
    elseif s.revoked == id or s.cancel then
        log(s, source, "reject_stale")
    elseif s.issued[action] then
        log(s, source, "reject_duplicate")
    elseif source ~= "ability" then
        log(s, source, "reject_move")
    else
        s.issued[action] = true
        log(s, source, action)
        send()
    end
end

-- Inputs from real callbacks. Duplicate and stale requests are injected locally.
local function propose(s, source, b, q)
    local name = cases[s.id]
    if s.phase == "reset" or s.phase == "wait" then return end
    if s.phase == "retreat" then
        if source == "item" and not s.replayed and DotaTime() > s.cancelTime then
            s.replayed = true
            if name == "unsafe" then
                log(s, source, "stale_call")
                b:Action_UseAbility(q)
            else
                submit(s, source, s.id, "call", function() b:Action_UseAbility(q) end)
            end
        end
        return
    end
    if s.cancel then return end
    local cancel = (source == "mode" and
        ((name == "before" and s.phase == "armed") or
         ((name == "landed" or name == "unsafe") and s.phase == "landed")))
        or (source == "item" and s.phase == "casting" and
            ((name == "windup" and q:IsInAbilityPhase()) or
             (name == "late" and q:GetCooldownTimeRemaining() > 0)))
    if cancel then
        s.cancel = true
        log(s, source, "cancel")
    elseif source == "item" and s.sent and not s.duplicate then
        s.duplicate = true
        submit(s, source, s.id, "blink", function()
            b:Action_UseAbilityOnLocation(b:GetItemInSlot(0), s.destination)
        end)
    elseif source == "mode" and not s.busy then
        s.busy = true
        submit(s, source, s.id, "move", function() b:Action_MoveToLocation(back) end)
    end
end

local function step(source)
    if GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local b = GetBot()
    if not b or b:IsIllusion() or b:GetPlayerID() ~= 2 then return end
    local t = DotaTime()
    if not b.mindBlink then b.mindBlink = {id=1, phase="reset", since=t} end
    local s = b.mindBlink
    if s.phase == "done" then return end
    local q = b:GetAbilityByName("axe_berserkers_call")
    if b:GetUnitName() ~= "npc_dota_hero_axe" or not b:IsAlive() or not q then return finish(s, "actor") end
    if source ~= "ability" then return propose(s, source, b, q) end
    local name = cases[s.id]
    local dagger = b:GetItemInSlot(0)
    if t - s.since > 38 then return finish(s, "timeout_" .. name .. "_" .. s.phase) end
    if s.phase == "reset" then
        b:Action_ClearActions(true)
        b:Action_MoveToLocation(home)
        s.phase = "wait"
        return
    end
    local u = enemy()
    if s.phase == "wait" then
        if t < 1 or not dagger or dagger:GetName() ~= "item_blink" or not dagger:IsFullyCastable()
            or not q:IsFullyCastable() or q:GetLevel() ~= 1 or not u or u:IsInvulnerable()
            or GetUnitToLocationDistance(b, home) > 100 then return end
        local distance = GetUnitToUnitDistance(b, u)
        if distance < 600 or distance > 1050 then return end
        s.phase, s.start, s.issued = "armed", t, {}
        log(s, source, "start")
        return
    end
    if not dagger or dagger:GetName() ~= "item_blink" then return finish(s, "item") end
    if s.phase == "armed" and s.id > 1 and not s.delayed then
        -- Replay an old plan through the authorized writer after the ID changes.
        s.delayed = true
        submit(s, source, s.id - 1, "call", function() b:Action_UseAbility(q) end)
    end
    if s.cancel and s.phase ~= "retreat" then
        s.phase, s.revoked, s.cancelTime = "retreat", s.id, t
        log(s, source, "stop")
        b:Action_ClearActions(true)
        b:Action_MoveToLocation(name == "before" and back or home)
        log(s, source, "escape")
    elseif s.phase == "armed" and name ~= "before" and u and not u:IsInvulnerable() then
        s.phase, s.sent = "jump", true
        s.destination = u:GetLocation()
        submit(s, source, s.id, "blink", function() b:Action_UseAbilityOnLocation(dagger, s.destination) end)
    elseif s.phase == "jump" and dagger:GetCooldownTimeRemaining() > 0
        and GetUnitToLocationDistance(b, home) > 500 then
        s.phase = "landed"
        log(s, source, "landed")
    elseif s.phase == "landed" and name ~= "landed" and name ~= "unsafe" then
        if not u or u:IsInvulnerable() or GetUnitToUnitDistance(b, u) > q:GetSpecialValueInt("radius")
            or not q:IsFullyCastable() or b:IsStunned() or b:IsSilenced() then
            return finish(s, "target_" .. name)
        end
        s.phase = "casting"
        submit(s, source, s.id, "call", function() b:Action_UseAbility(q) end)
    end
    local seen = nearby(b, q)
    if seen ~= s.near or t - (s.last or -1) >= 0.1 or s.windup ~= q:IsInAbilityPhase()
        or s.cool ~= (q:GetCooldownTimeRemaining() > 0) then
        s.near = seen
        s.last, s.windup, s.cool = t, q:IsInAbilityPhase(), q:GetCooldownTimeRemaining() > 0
        log(s, source, "tick")
    end
    if t - s.start >= 6 then
        log(s, source, "end")
        if s.id == #cases then finish(s, "ok")
        else b.mindBlink = {id=s.id+1, phase="reset", since=t} end
    end
end

return step
