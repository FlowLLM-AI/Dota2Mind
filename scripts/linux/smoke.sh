#!/usr/bin/env bash
# A bounded in-engine HTTP probe. No match result is inferred.
set -euo pipefail
umask 077
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
base=${DOTA2_HOME:-"$HOME/.local/share/dota2mind"}
export DOTA2_HOME=$base
bash "$here/dota.sh" check
cd "$base"
base=$(pwd -P)
exec 9<steam-install.lock
flock -sn 9 || { echo 'Wait for SteamCMD to exit.' >&2; exit 1; }
[[ -s game/game/dota/maps/dota.vpk && -d src/oha-cb814c6/bots && -s login/linux64/steamclient.so ]] ||
    { echo 'Need dota.vpk, OpenHyperAI snapshot and SteamCMD runtime.' >&2; exit 1; }
compiler=${RUSTC:-rustc}
if [[ -z ${RUSTC:-} && -x runtime/rust/bin/rustc ]]; then compiler=runtime/rust/bin/rustc; fi
runner=(docker)
if ! docker info >/dev/null 2>&1; then runner=(sudo -n docker); fi
mkdir -p runs
d=$(mktemp -d "$base/runs/smoke-XXXXXXXX")
echo "run=$d"
mkdir -p "$d/vscripts" "$d/home/.steam/sdk64"
cp -a game/game/dota/scripts/vscripts/. "$d/vscripts/"
if [[ -e "$d/vscripts/bots" || -L "$d/vscripts/bots" ]]; then
    echo "Existing bots directory. Refusing to mix scripts." >&2
    exit 1
fi
cp -a src/oha-cb814c6/bots "$d/vscripts/"
cp -a src/oha-cb814c6/game/. "$d/vscripts/game/"
mv "$d/vscripts/bots/ability_item_usage_generic.lua" "$d/vscripts/bots/oha_ability_item_usage.lua"
cp "$here/probe/ability_item_usage_generic.lua" "$d/vscripts/bots/"
cp login/linux64/steamclient.so "$d/home/.steam/sdk64/"
"$compiler" --edition=2021 -O "$here/probe/echo.rs" -o "$d/echo"
# shellcheck disable=SC2016
"${runner[@]}" run --pull=never --rm --name "d2m-${d##*/}" --network none --init \
    --cpus 4 --memory=6g --pids-limit 512 --ulimit core=0 --cap-drop ALL --security-opt=no-new-privileges \
    -v "$base/game/game:/dota/game:ro" -v "$d:/case" -v "$d/vscripts:/dota/game/dota/scripts/vscripts:ro" \
    -e HOME=/case/home -e LD_LIBRARY_PATH=/dota/game/bin/linuxsteamrt64:/dota/game/dota/bin/linuxsteamrt64 \
    -e ENABLE_PATHMATCH=1 -w /dota/game "dota2mind-local:jammy-$EUID" bash -c '
        /case/echo >/case/echo.log 2>&1 &
        timeout -k 8s 135s stdbuf -oL -eL ./bin/linuxsteamrt64/dota2 \
            -dedicated -insecure -nogc -nowatchdog -console -fill_with_bots \
            +sv_lan 1 +sv_hibernate_when_empty 0 +dota_start_ai_game 1 \
            +dota_surrender_on_disconnect 0 +dota_auto_surrender_all_disconnected_timeout 86400 \
            +sv_cheats 1 +host_timescale 4 +dota_force_gamemode 1 +map dota >/case/stdout.log 2>&1
        rc=$?
        echo "$rc" > /case/exit-code
        if [[ $rc != 124 ]]; then exit "$rc"; fi'
awk '
    /DOTA_GAMERULES_STATE_GAME_IN_PROGRESS/ {active=1}
    /Script Runtime Error|MIND_ERROR|FATAL ERROR/ {errors++}
    $1=="MIND_TICK" && active {seen[$2,$3]=1}
    $1=="MIND_HTTP" && active {
        if ($4!="ok") bad++
        else if (seen[$2,$3] && !answered[$2,$3]++) {team[$2]++}
    }
    END {
        printf "In-game echoes: Radiant %d/5, Dire %d/5. Script/probe/fatal errors: %d. Mismatches: %d.\n",team[2],team[3],errors,bad
        exit !(active && team[2]==5 && team[3]==5 && !bad && !errors)
    }
' "$d/stdout.log"
