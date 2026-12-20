-- Build only the isolated run copy of OpenHyperAI cb814c6.
local root = "/case/vscripts/bots/"
local function read(path)
    local f = assert(io.open(path, "rb"))
    local text = assert(f:read("*a"))
    f:close()
    return text
end

local function write(file, text)
    local path = root .. file
    assert(load(text, "@" .. path, "t"))
    local f = assert(io.open(path, "wb"))
    assert(f:write(text))
    assert(f:close())
end

local function patch(file, transform)
    write(file, transform(read(root .. file)))
end

local function replace(text, old, new, expected)
    local offset, pieces, count = 1, {}, 0
    while true do
        local first, last = text:find(old, offset, true)
        if not first then break end
        pieces[#pieces+1] = text:sub(offset, first-1)
        pieces[#pieces+1] = new
        offset, count = last+1, count+1
    end
    assert(count == (expected or 1), "OpenHyperAI source mismatch: " .. old)
    pieces[#pieces+1] = text:sub(offset)
    return table.concat(pieces)
end

patch("ability_item_usage_generic.lua", function(text)
    -- Both Kez weapon branches may encounter empty slots.
    local changed, count = text:gsub(
        "local sAbilityName = hAbility:GetName%(%)%s+if hAbility ~= nil then",
        "if hAbility ~= nil then\n\t\t\t\t\t\t\tlocal sAbilityName = hAbility:GetName()")
    assert(count == 2, "Expected both Kez branches")
    -- Jidi Pollen Bag needs the current holder's position. botLocation is
    -- a local in a different callback, not a global shared by item handlers.
    local pollen = assert(changed:match('(X%.ConsiderItemDesire%["item_jidi_pollen_bag"%] = function.-\nend)'))
    local fixed = replace(pollen, "J.GetEnemiesNearLoc(botLocation, nRadius)",
        "J.GetEnemiesNearLoc(bot:GetLocation(), nRadius)\n    bot.mindPollenChecked = true")
    -- X.SetUseItem expects the string 'none' for untargeted items.
    fixed = replace(fixed, "nil, ITEM_TARGET_TYPE_NONE", "nil, 'none'", 2)
    changed = replace(changed, pollen, fixed)
    -- Mandible's damage estimate references a name local to another item.
    -- Reuse this callback's current list. Unknown risk must not imply zero damage.
    changed = replace(changed, "local enemyDamage = 0\n\t\t\tfor _, enemyHero in pairs(nEnemyHeroes) do",
        [[if not hNearbyEnemyHeroList then return BOT_ACTION_DESIRE_NONE end
            local enemyDamage = 0
            for _, enemyHero in pairs(hNearbyEnemyHeroList) do]])
    changed = replace(changed, "bot:Action_UseAbilityOnTree( hItem, hItemTarget )", [[if hItem:GetName() == 'item_tango' or hItem:GetName() == 'item_tango_single' then
            J.TryTango(bot, hItem, hItemTarget)
        else
            bot:Action_UseAbilityOnTree( hItem, hItemTarget )
        end]])
    -- Keep Valve's per-bot callback scope. Never dofile the whole entry point.
    local prefix = assert(changed:match("^(.*\n)return X%s*$"), "Missing generic return")
    local observe = read("/probe/observe.lua")
    if arg[1] == "shadow" then
        observe = replace(observe, "local last, count", [[local shadow=require(GetScriptDirectory().."/mind_shadow")
local last, count]])
        observe = replace(observe, "local t = DotaTime()", "local t = DotaTime()\n    shadow.tick(bot,t)")
    end
    if arg[1] == "api" then
        observe = replace(observe, "local last, count", read("/probe/api.lua") .. "\nlocal last, count")
        observe = replace(observe, "local seq = count", "local seq = count\n    sampleAPI(bot, t, seq)")
    end
    return prefix .. "do\n" .. observe .. "\nend\nreturn X\n"
end)

-- The sandbox may omit debug. Let the original error handlers return their
-- fallback values, but retain evidence of every call for diagnosis.
patch("FunLib/aba_global_overrides.lua", function(text)
    local changed, count = text:gsub('\n(\t+)print%("Stack Trace:", debug%.traceback%(%)%)',
        function(indent)
            return '\n' .. indent .. 'if debug and debug.traceback then print("Stack Trace:", debug.traceback())'
                .. ' else orig_print("MIND_FALLBACK traceback_unavailable") end'
        end)
    assert(count == 5, "Unexpected number of traceback sites")
    if arg[1] == "api" then
        changed = replace(changed, "orig_GetTeamPlayers = orig_GetTeamPlayers,",
            "mindNearby = originalGetNearbyHeroes,\n    orig_GetTeamPlayers = orig_GetTeamPlayers,")
    end
    return changed
end)

patch("BotLib/hero_antimage.lua", function(text)
    return replace(text, "if not CounterSpellAlly:IsTrained()", [[CounterSpellAlly = bot:GetAbilityByName('antimage_counterspell_ally')
    if not CounterSpellAlly or not CounterSpellAlly:IsTrained()]])
end)

-- A target handle can outlive vision. Skip only comparisons that need live HP.
for _, file in ipairs({"mode_farm_generic.lua", "mode_retreat_generic.lua"}) do
    patch(file, function(text)
        text = replace(text, "if botTarget ~= nil and botTarget:IsHero()",
                             "if botTarget ~= nil and botTarget:CanBeSeen() and botTarget:IsHero()")
        if file == "mode_farm_generic.lua" then
            -- This snapshot references a missing predicate. Keep the current
            -- camp when the risk of an optional switch cannot be evaluated.
            text = replace(text, "and not J.Site.IsCampDangerous(bot, nearest)",
                                 "and J.Site.IsCampDangerous and not J.Site.IsCampDangerous(bot, nearest)")
            text = replace(text, "and J.GetHP(botTarget) > J.GetHP(bot) - 0.15",
                                 "and botTarget:CanBeSeen() and J.GetHP(botTarget) > J.GetHP(bot) - 0.15")
        end
        return text
    end)
end

-- Roaming, laning and item callbacks can all dispatch the same Tango order.
patch("FunLib/jmz_func.lua", function(text)
    local prefix = assert(text:match("^(.*\n)return J%s*$"), "Missing jmz_func return")
    return prefix .. read("/probe/tango.lua") .. "\nreturn J\n"
end)
for _, file in ipairs({"mode_roam_generic.lua", "FunLib/override_generic/mode_laning_generic.lua"}) do
    patch(file, function(text)
        local changed, n = text:gsub("bot:Action_UseAbilityOnTree%(%s*hItem, tangoTarget%s*%)",
                                     "J.TryTango(bot, hItem, tangoTarget)")
        assert(n == 1, "Unexpected Tango call in " .. file)
        return changed
    end)
end

if arg[1] == "axe" or arg[1] == "regression" or arg[1] == "swapped" or arg[1] == "api" or arg[1] == "shadow" then
    patch("hero_selection.lua", function(text)
        local draft = [=[
            local heroes = {
                "antimage", "bane", "bristleback", "jakiro", "shadow_shaman",
                "kez", "lycan", "legion_commander", "mirana", "disruptor"
            }
            local finalPick = "npc_dota_hero_" .. assert(heroes[(id + OFFSET) % 10 + 1])
        ]=]
        local offset = arg[1] == "swapped" and "5" or "0"
        if arg[1] == "axe" or arg[1] == "api" or arg[1] == "shadow" then draft = replace(draft, '"bristleback"', '"axe"') end
        return replace(text, "local finalPick = PickHeroForBotSlot(i, id)", replace(draft, "OFFSET", offset))
    end)
end

if arg[1] == "axe" then
    do
        local code = read("/probe/observe.lua")
        code = replace(code, "local tick = X.AbilityUsageThink", "")
        code = replace(code, "function AbilityUsageThink()\n    tick()", "local function heartbeat()")
        write("axe_heartbeat.lua", replace(code, "X.AbilityUsageThink = AbilityUsageThink",
            "return {tick=heartbeat, log=record}"))
    end
    patch("../game/gameinit.lua", function(text)
        return text .. "\n" .. read(root .. "events.lua")
    end)
end

if arg[3] == "aggressive" then
    patch("FunLib/aba_push.lua", function(text)
        -- Keep the original choice of lane, objective targeting and safety caps.
        text = replace(text, "local nMaxDesire = 0.82", [[local rally = gameState.currentTime >= 900
        and gameState.aliveAllyCount >= 3 and gameState.aliveAllyCount >= gameState.aliveEnemyCount
        and (gameState.aliveAllyCount > gameState.aliveEnemyCount or gameState.hasAegis
             or gameState.teamNetworth - gameState.enemyNetworth >= 8000 or gameState.currentTime >= 1800)
        and jmz.GetHP(bot) >= 0.6
    local nMaxDesire = rally and 0.93 or 0.82]])
        text = replace(text, "if #alliesHere <= 1 and gameState.aliveEnemyCount >= 3 then",
            "if #alliesHere <= 1 and gameState.aliveEnemyCount >= 3 and not (rally and #enemiesHere == 0) then")
        text = replace(text, "math.min(nMaxDesire, 0.41)", "math.min(nMaxDesire, rally and 0.78 or 0.41)")
        return replace(text, "if allowNumbers then", [[if allowNumbers then
            if rally and isCurrentLanePushLane then
                bot.mindRallyAt = currentTime
                nPushDesire = nPushDesire + 0.7
            end]])
    end)
end

if arg[2] == "full" then
    patch("../game/gameinit.lua", function(text)
        return text .. "\n" .. read("/probe/result.lua")
    end)
end

if arg[1] == "shadow" then
    local observer = 'require(GetScriptDirectory().."/mind_shadow").cast'
    patch("BotLib/hero_bane.lua", function(text)
        local before = "if abilityWFirstType ~= nil"
        return replace(text, before, observer .. [[(bot, abilityW, castWTarget,
            abilityW:GetSpecialValueInt('brain_sap_damage') + talent7Damage)
        ]] .. before)
    end)
    patch("BotLib/hero_axe.lua", function(text)
        local order = "bot:ActionQueue_UseAbilityOnEntity( abilityR, castRTarget )"
        return replace(text, order, observer .. [[(bot, abilityR, castRTarget,
            150 + 100 * abilityR:GetLevel() + (talent5:IsTrained() and talent5:GetSpecialValueInt('value') or 0))
        ]] .. order)
    end)
    patch("../game/gameinit.lua", function(text)
        return text .. "\n" .. read("/probe/shadow_events.lua")
    end)
end
