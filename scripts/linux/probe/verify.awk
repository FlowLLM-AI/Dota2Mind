# Only match replies to requests issued during the actual match.
BEGIN {
    split("antimage bane bristleback jakiro shadow_shaman kez lycan legion_commander mirana disruptor", roster)
    if (lineup == "api" || lineup == "shadow" || lineup == "axe") roster[3] = "axe"
}
/DOTA_GAMERULES_STATE_GAME_IN_PROGRESS/ { active = 1 }
/Script Runtime Error|Script Compile Error|MIND_ERROR|FATAL ERROR|[Ee]rror loading script/ { errors++ }
/GetUnitToLocationDistance parameter 2: expected vectorws but got void/ { missingLocation++ }
/currently running bot or its minions/ { ownership++ }
/called on an entity.*cannot be seen/ { visibility++ }
/^MIND_FALLBACK / { fallback++ }
lineup == "api" && active && $1 == "MIND_API" {
    # id time raw method filtered queue seq item_count last_ability_seq item_owner
    apiKey = $2 SUBSEP $8
    if (NF != 11 || apiKey in samples || $11 != $2 || $10 != $8-1 ||
        $8 !~ /^[1-9][0-9]*$/ || $9 !~ /^[1-9][0-9]*$/ || $10 !~ /^[0-9]+$/ ||
        $9 <= itemCount[$2] || $7 !~ /^[0-9]+$/) bad++
    itemCount[$2] = $9
    samples[apiKey] = $3
    if ($4 == "nil" || $5 == "nil" || $6 == "nil") unavailable++
    if ($4 != $5) changed++
    if ($5 != $6) filtered++
    if ($4 ~ /hidden/) hidden++
    if ($4 ~ /[0-9]/) visible++
    if ($7 > 0) queued++
    apiCount++
}
lineup == "api" && active && $1 == "MIND_AXE" {
    if (NF != 7 || $2 != 2 || $3 in axe || $4 !~ /^[0-9]+$/ || $5 !~ /^[0-9]+$/ ||
        $6 !~ /^(true|false)$/ || $7 !~ /^[0-9]+([.][0-9]+)?$/) bad++
    axe[$3] = 1
    if ($4 > 0 && $5 > 0) trained++
    axeCount++
}
/tried to execute invalid order/ {
    rejected++
    reason = $0
    sub(/^.*tried to execute invalid order /, "", reason)
    reasons[reason]++
}
$1 == "MIND_TICK" {
    key = $2 SUBSEP $3 SUBSEP $8
    if ((NF != 8 && NF != 9) || $2 !~ /^[23]$/ || $3 !~ /^[0-9]+$/ || $8 !~ /^[0-9]+$/ || key in sent) {
        bad++
        next
    }
    sent[key] = active ? 1 : 0
    if (!active) next
    if (lineup == "api") {
        apiKey = $3 SUBSEP $8
        if (!(apiKey in samples) || samples[apiKey] != $5) bad++
        if ($3 == 2) {
            if (!($5 in axe)) bad++
            axeTicks++
        }
    }
    # Older logs lack the unscaled timestamp. Exclude pregame and startup.
    if (NF == 9) {
        if (!timed) { startGame = $5; startReal = $9; timed = 1 }
        gameSeconds = $5 - startGame
        realSeconds = $9 - startReal
    }
    if (lineup == "regression" || lineup == "swapped" || lineup == "api" || lineup == "shadow" || lineup == "axe") {
        slot = ($3 + (lineup == "swapped" ? 5 : 0)) % 10 + 1
        if ($3 > 9 || $2 != ($3 < 5 ? 2 : 3) || $4 != "npc_dota_hero_" roster[slot]) wrong++
    }
    if ($3 in side && side[$3] != $2) wrong++
    side[$3] = $2
    requests++
}
$1 == "MIND_HTTP" {
    key = $2 SUBSEP $3 SUBSEP $6
    if (NF != 6 || !(key in sent) || key in received || $4 != "ok") {
        bad++
        next
    }
    received[key] = 1
    if (!sent[key]) next
    replies++
    if (!answered[$2,$3]++) team[$2]++
}
END {
    if (lineup == "api") {
        if (apiCount != requests || axeCount != axeTicks || !trained || !visible || unavailable || changed) bad++
        printf "API samples %d, visible %d, hidden %d, unavailable %d, raw/method differences %d, method/J differences %d, queued %d, learned Call %d.\n", apiCount,visible,hidden,unavailable,changed,filtered,queued,trained
    }
    printf "In-game echoes: Radiant %d/5, Dire %d/5, replies %d/%d, invalid %d, wrong lineup %d.\n", team[2],team[3],replies,requests,bad,wrong
    printf "Script/probe/fatal errors %d, cross-unit warnings %d, visibility warnings %d.\n",errors,ownership,visibility
    printf "Rejected orders (diagnostic only): %d.\n", rejected
    if (fallback) printf "Upstream fallback calls without traceback: %d.\n", fallback
    if (missingLocation) printf "Missing location arguments: %d.\n", missingLocation
    for (reason in reasons) printf "  %d x %s\n", reasons[reason], reason
    if (realSeconds > 0)
        printf "Observed speed: %.2fx (%.2f game seconds / %.2f real seconds).\n", gameSeconds/realSeconds, gameSeconds, realSeconds
    exit !(active && team[2]==5 && team[3]==5 && requests==replies && !wrong && !errors && !bad && !ownership && !visibility && !missingLocation)
}
