-- Deployed as bot_generic.lua only in an isolated --actions match.
-- All other heroes stay idle. Axe runs one intervention per trial.
local cases = {
    "base", "normal", "push", "queue", "clear", "stop",
    "cast_base", "cast_clear", "cast_stop", "cast_normal", "cast_push", "cast_queue",
    "cast_late", "cast_escape", "pending_base", "pending_normal", "pending_clear",
    "pending_stop", "pending_escape"
}
local origin = Vector(-6200, -6000, 0)
local a = Vector(-5500, -6000, 0)
local b = Vector(-6200, -5300, 0)
local c = Vector(-6800, -6000, 0)
local index, state = 1, "reset"
local started, previous, sampled, intervened, learned

local function finish(reason)
    state = "done"
    print("MIND_ACTIONS_END " .. reason)
end

local function sample(bot, q, event)
    local t = DotaTime()
    local queued = {}
    for i = 0, bot:NumQueuedActions() - 1 do
        queued[i+1] = tostring(bot:GetQueuedActionType(i))
    end
    local pos = bot:GetLocation()
    local flags = string.format("%d %s %d %d %d", bot:GetCurrentActionType(),
        #queued == 0 and "-" or table.concat(queued, ","),
        q:IsInAbilityPhase() and 1 or 0, bot:IsCastingAbility() and 1 or 0,
        bot:HasModifier("modifier_axe_berserkers_call_armor") and 1 or 0)
    if event == "tick" and flags == previous and t - sampled < 0.10 then return end
    previous, sampled = flags, t
    print(string.format("MIND_ACTION %s %s %.3f %.1f %.1f %s %.3f %.1f",
        cases[index], event, t, pos.x, pos.y, flags, q:GetCooldownTimeRemaining(), bot:GetMana()))
end

local function intervene(bot, name)
    if name == "normal" then bot:Action_MoveToLocation(c)
    elseif name == "push" then bot:ActionPush_MoveToLocation(c)
    elseif name == "queue" then bot:ActionQueue_MoveToLocation(c)
    elseif name == "clear" then bot:Action_ClearActions(false)
    elseif name == "stop" or name == "late" then bot:Action_ClearActions(true)
    elseif name == "escape" then
        bot:Action_ClearActions(true)
        bot:Action_MoveToLocation(c)
    end
end

function Think()
    if state == "done" or GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local bot = GetBot()
    if not bot or bot:GetPlayerID() ~= 2 or bot:IsIllusion() then return end
    if bot:GetUnitName() ~= "npc_dota_hero_axe" or not bot:IsAlive() then return finish("actor") end
    local q = bot:GetAbilityByName("axe_berserkers_call")
    if not q then return finish("missing_skill") end
    local t = DotaTime()
    if not learned then
        learned = true
        if q:GetLevel() == 0 then bot:ActionImmediate_LevelAbility(q:GetName()) end
        print("MIND_ACTOR 2 axe " .. tostring(BOT_ACTION_TYPE_MOVE_TO) .. " " ..
            tostring(BOT_ACTION_TYPE_DELAY) .. " " .. tostring(BOT_ACTION_TYPE_ATTACKMOVE))
        return
    end
    local name = cases[index]
    local cast = name:match("^cast_(.*)")
    local pending = name:match("^pending_(.*)")
    if state == "reset" then
        bot:Action_ClearActions(true)
        -- Return to the fountain between trials, never during a measurement.
        bot:Action_MoveToLocation(c)
        state, started = "refill", t
    elseif state == "refill" then
        if t - started > 30 then return finish("refill_" .. name) end
        if bot:GetMana() < 190 or GetUnitToLocationDistance(bot, c) > 100 then return end
        bot:Action_MoveToLocation(origin)
        state, started = "ready", t
    elseif state == "ready" then
        if t - started > 30 then return finish("not_ready_" .. name) end
        if bot:GetCurrentActionType() ~= BOT_ACTION_TYPE_IDLE or GetUnitToLocationDistance(bot, origin) > 100
           or bot:NumQueuedActions() > 0 or not q:IsFullyCastable() or q:GetLevel() ~= 1 then return end
        started, state, intervened = t, "trial", false
        sample(bot, q, "start")
        if cast then
            bot:Action_UseAbility(q)
        else
            bot:Action_MoveToLocation(a)
            bot:ActionQueue_Delay(0.6)
            if pending then bot:ActionQueue_UseAbility(q)
            else bot:ActionQueue_AttackMove(b) end
        end
        sample(bot, q, "sent")
    else
        local trigger = not cast and t - started >= 0.4
        if cast == "late" then trigger = q:GetCooldownTimeRemaining() > 0
        elseif cast then trigger = q:IsInAbilityPhase() end
        if not intervened and trigger then
            sample(bot, q, "before")
            intervene(bot, pending or cast or name)
            sample(bot, q, "after")
            intervened = true
        end
        if t - started >= (cast and 4 or 14) then
            sample(bot, q, "end")
            if not intervened then return finish("missed_" .. name) end
            index, state = index + 1, "reset"
            if not cases[index] then finish("ok") end
        else
            sample(bot, q, "tick")
        end
    end
end
