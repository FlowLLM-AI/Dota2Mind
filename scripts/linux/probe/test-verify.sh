#!/usr/bin/env bash
# Offline fixtures: no Steam, Dota or Docker required.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
heroes=(antimage bane bristleback jakiro shadow_shaman kez lycan legion_commander mirana disruptor)
fixture() {
    echo DOTA_GAMERULES_STATE_GAME_IN_PROGRESS
    for i in "${!heroes[@]}"; do
        team=$((2 + i / 5))
        echo "MIND_TICK $team $i npc_dota_hero_${heroes[i]} 1.00 0 0 1"
        echo "MIND_HTTP $team $i ok 1.00 1"
    done
}
verify() { awk -v lineup=regression -f verify.awk; }
reject() {
    if verify >/dev/null; then
        echo "Unexpected pass: $1" >&2
        exit 1
    fi
}
fixture | verify
fixture | awk '/^MIND_TICK/ { $5 = 10 + 4 * $3; $9 = 99 + $3 } { print }' |
    verify | grep -q 'Observed speed: 4\.00x'
{ fixture; echo "Client tried to execute invalid order (20). Unit is dead."; } |
    verify | grep -q 'Rejected orders (diagnostic only): 1\.'
{
    echo "MIND_TICK 2 0 npc_dota_hero_antimage -5.00 0 0 0"
    fixture
    echo "MIND_HTTP 2 0 ok 1.00 0"
} | verify | grep -q 'replies 10/10,'
{
    echo "MIND_TICK 2 0 npc_dota_hero_antimage -5.00 0 0 0"
    fixture | sed '/^MIND_HTTP 2 0 /d'
    echo "MIND_HTTP 2 0 ok 1.00 0"
} | reject "late pregame reply masking a lost request"
fixture | sed '/^MIND_TICK 2 0 /p' | reject "duplicate request"
fixture | sed '/^MIND_HTTP 3 9 /d' | reject "lost reply"
fixture | sed '/^MIND_HTTP 3 9 /p' | reject "duplicate reply"
fixture | sed 's/ok 1.00 1/ok 1.00 2/' | reject "wrong sequence"
fixture | sed 's/antimage/axe/' | reject "wrong hero"
fixture | sed 's/ ok / bad /' | reject "mismatch"
fixture | sed '1d' | reject "not started"
for message in "Script Runtime Error" "MIND_ERROR" "FATAL ERROR" \
    "GetUnitToLocationDistance parameter 2: expected vectorws but got void." \
    "NumQueuedActions called on an entity that isn't the currently running bot or its minions!" \
    "GetMaxHealth called on an entity that cannot be seen!"; do
    { fixture; echo "$message"; } | reject "$message"
done
echo "Smoke log fixtures passed."

api_fixture() {
    fixture | sed 's/bristleback/axe/' | awk '
        /^MIND_TICK/ {
            print "MIND_API", $3, $5, "7,hidden 7,hidden 7 0 1 10 0", $3
            if ($3 == 2) print "MIND_AXE 2 1.00 1 315 true 0.00"
        }
        { print }'
}
api_verify() { awk -v lineup=api -f verify.awk; }
api_fixture | api_verify
for change in '/^MIND_AXE/d' '/^MIND_API 3 /d' 's/ 10 0 / 10 9 /' 's/7,hidden 7,hidden/7,hidden 7/'; do
    if api_fixture | sed "$change" | api_verify >/dev/null; then
        echo "Unexpected API pass: $change" >&2
        exit 1
    fi
done
echo "API fixtures passed."
