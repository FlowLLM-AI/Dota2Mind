#!/usr/bin/env bash
# Shared engine launcher for a bounded probe or a full match.
set -euo pipefail
umask 077
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
usage() {
    echo "Usage: bash smoke.sh [--regression|--swapped|--shadow|--axe [--lane-test baseline|finish] [--wave] [--growth] [--guard] [--route shadow|live] [--threads auto|1..8]|--axe-drill [--growth]|--api|--native|--actions|--dynamic|--damage [--grave]|--combo sap-first|blade-first|expire|--blink|--duo|--tactics|--compare now|later|retreat|--motion v1|v2 [--exit-after-call]|--adaptive v2|v3|--decision|--team HZ] [--timescale INTEGER] [--full] [--aggressive]" >&2
    exit 2
}
lineup=normal
threads=
wave=false
lane_test=
guard=false
route=
growth=false
grave=false
mode=smoke
profile=standard
scale=
arm=
motion=false
release=false
experiment=standard
while (( $# )); do
    case "$1" in
        --lane-test)
            [[ -z $lane_test && ${2:-} =~ ^(baseline|finish)$ ]] || usage
            lane_test=$2
            shift ;;
        --wave) wave=true ;;
        --guard) guard=true ;;
        --route)
            [[ -z $route && ${2:-} =~ ^(shadow|live)$ ]] || usage
            route=$2
            shift ;;
        --growth) growth=true ;;
        --axe-drill)
            [[ $lineup == normal ]] || usage
            lineup=axe_drill ;;
        --threads)
            [[ -z $threads && ${2:-} =~ ^(auto|[1-8])$ ]] || usage
            threads=$2
            shift ;;
        --grave) grave=true ;;
        --combo)
            [[ $lineup == normal && ${2:-} =~ ^(sap-first|blade-first|expire)$ ]] || usage
            lineup=combo
            combo=$2
            shift ;;
        --exit-after-call) release=true ;;
        --adaptive)
            [[ $lineup == normal && ${2:-} =~ ^v[23]$ ]] || usage
            lineup=tactics
            arm=$2
            experiment=adaptive
            motion=true
            release=true
            shift ;;
        --motion)
            [[ $lineup == normal && ${2:-} =~ ^v[12]$ ]] || usage
            lineup=tactics
            arm=$2
            motion=true
            shift ;;
        --compare)
            [[ $lineup == normal && ${2:-} =~ ^(now|later|retreat)$ ]] || usage
            lineup=tactics
            arm=$2
            shift ;;
        --team)
            [[ $lineup == normal && ${2:-} =~ ^(5|10|20)$ ]] || usage
            lineup=team
            hz=$2
            shift ;;
        --regression|--swapped|--shadow|--axe|--api|--native|--actions|--dynamic|--damage|--blink|--duo|--tactics|--decision)
            [[ $lineup == normal ]] || usage
            lineup=${1#--} ;;
        --full) mode=full ;;
        --aggressive) profile=aggressive ;;
        --timescale)
            [[ ${2:-} =~ ^[1-9][0-9]*$ ]] || usage
            scale=$2
            shift ;;
        *) usage ;;
    esac
    shift
done
if [[ -n $lane_test ]]; then
    [[ $lineup == axe && $mode == smoke && -z $route ]] || usage
    mode=full
fi
if [[ ( $wave == true || $guard == true || -n $route ) && $lineup != axe ]]; then usage; fi
if [[ ( -n $threads || $growth == true ) && $lineup != axe && $lineup != axe_drill ]]; then usage; fi
if [[ $grave == true && $lineup != damage ]]; then usage; fi
if [[ $release == true && $motion != true ]]; then usage; fi
if [[ $lineup == api && $mode == full ]]; then usage; fi
if [[ ( $lineup == axe || $lineup == shadow ) && ( $mode != full || $profile != standard ) ]]; then usage; fi
isolated=no
if [[ $lineup == team ]]; then scale=${scale:-2}; fi
observe=no
case $lineup in
    dynamic|damage|combo) observe=yes; scale=${scale:-8} ;;
esac
if [[ $lineup == duo || $lineup == tactics ]]; then scale=${scale:-4}; fi
if [[ $lineup == axe_drill ]]; then scale=${scale:-8}; fi
scale=${scale:-32}
if [[ $lineup == axe_drill || $lineup == native || $observe == yes || $lineup == actions || $lineup == blink || $lineup == decision || $lineup == duo || $lineup == tactics || $lineup == team ]]; then
    isolated=yes
    if [[ $mode == full || $profile == aggressive ]]; then usage; fi
fi
base=${DOTA2_HOME:-"$HOME/.local/share/dota2mind"}
export DOTA2_HOME=$base
bash "$here/dota.sh" check
cd "$base"
base=$(pwd -P)
exec 9<steam-install.lock
flock -sn 9 || { echo 'Wait for SteamCMD to exit.' >&2; exit 1; }
[[ -s game/game/dota/maps/dota.vpk && -s login/linux64/steamclient.so ]] ||
    { echo 'Need dota.vpk and SteamCMD runtime.' >&2; exit 1; }
[[ $isolated == yes || -d src/oha-cb814c6/bots ]] ||
    { echo 'Need OpenHyperAI snapshot.' >&2; exit 1; }
compiler=${RUSTC:-rustc}
if [[ -z ${RUSTC:-} && -x runtime/rust/bin/rustc ]]; then compiler=runtime/rust/bin/rustc; fi
runner=(docker)
if ! docker info >/dev/null 2>&1; then runner=(sudo -n docker); fi
mkdir -p runs
prefix=$mode
if [[ -n $lane_test ]]; then prefix=lane; fi
d=$(mktemp -d "$base/runs/$prefix-XXXXXXXX")
echo "run=$d"
mkdir -p "$d/vscripts" "$d/home/.steam/sdk64"
cp -a game/game/dota/scripts/vscripts/. "$d/vscripts/"
if [[ -e "$d/vscripts/bots" || -L "$d/vscripts/bots" ]]; then
    echo "Existing bots directory. Refusing to mix scripts." >&2
    exit 1
fi
if [[ $isolated == yes ]]; then
    mkdir "$d/vscripts/bots"
    cp "$here/probe/native/hero_selection.lua" "$d/vscripts/bots/"
    if [[ $lineup == axe_drill ]]; then
        echo 'function Think() end' > "$d/vscripts/bots/bot_generic.lua"
        echo 'return {tick=function() end,log=print}' > "$d/vscripts/bots/axe_heartbeat.lua"
        echo 'return {}' > "$d/vscripts/bots/axe_items.lua"
        printf '\n' >> "$d/vscripts/game/gameinit.lua"
        fixture=axe_drill
        if [[ $growth == true ]]; then fixture=axe_growth; fi
        cat "$here/probe/$fixture.lua" >> "$d/vscripts/game/gameinit.lua"
    elif [[ $lineup == team ]]; then
        echo "$hz" > "$d/hz"
        printf 'return {run="%s", hz=%s, seconds=300}\n' "${d##*/}" "$hz" > "$d/vscripts/bots/team_config.lua"
        cp "$here/probe/team.lua" "$d/vscripts/bots/ability_item_usage_generic.lua"
    elif [[ $lineup == duo || $lineup == tactics ]]; then
        cp "$here/probe/duo.lua" "$d/vscripts/bots/bot_generic.lua"
        setup=duo_setup
        if [[ -n $arm ]]; then
            setup=compare_setup
            echo "$arm" > "$d/arm"
        fi
        if [[ $release == true ]]; then echo yes > "$d/exit-after-call"; fi
        adaptive=false
        if [[ $experiment == adaptive ]]; then adaptive=true; fi
        printf 'return {run="%s", mode="%s", motion=%s, release=%s, adaptive=%s, compare=%s}\n' "${d##*/}" "$lineup" "$motion" "$release" "$adaptive" "$([[ -n $arm ]] && echo true || echo false)" > "$d/vscripts/bots/run_id.lua"
        {
            printf '\nlocal D2MScoring = %s\n' "$([[ $lineup == tactics ]] && echo true || echo false)"
            printf 'local D2MMotion = %s\n' "$motion"
            printf 'local D2MAdaptive = %s\n' "$adaptive"
            cat "$here/probe/blink_setup.lua" "$here/probe/$setup.lua"
        } >> "$d/vscripts/game/gameinit.lua"
    elif [[ $observe == yes ]]; then
        printf 'return "%s"\n' "${d##*/}" > "$d/vscripts/bots/run_id.lua"
        cp "$here/probe/$lineup.lua" "$d/vscripts/bots/bot_generic.lua"
        printf '\n' >> "$d/vscripts/game/gameinit.lua"
        if [[ $lineup == damage || $lineup == combo ]]; then
            echo 'function BuybackUsageThink() end' > "$d/vscripts/bots/ability_item_usage_generic.lua"
        fi
        if [[ $lineup == combo ]]; then
            echo "$combo" > "$d/combo-case"
            printf 'local D2MCombo = "%s"\n' "$combo" >> "$d/vscripts/game/gameinit.lua"
        elif [[ $lineup == damage ]]; then
            echo "$grave" > "$d/grave"
            echo "local D2MGrave = $grave" >> "$d/vscripts/game/gameinit.lua"
        fi
        cat "$here/probe/${lineup}_setup.lua" >> "$d/vscripts/game/gameinit.lua"
    elif [[ $lineup == actions ]]; then
        cp "$here/probe/actions.lua" "$d/vscripts/bots/bot_generic.lua"
    elif [[ $lineup == blink || $lineup == decision ]]; then
        cp "$here/probe/blink/"{ability_item_usage_generic,item_purchase_generic,mode_roam_generic}.lua "$d/vscripts/bots/"
        if [[ $lineup == decision ]]; then
            cp "$here/probe/decision.lua" "$d/vscripts/bots/blink_trial.lua"
            printf 'return "%s"\n' "${d##*/}" > "$d/vscripts/bots/run_id.lua"
        else
            cp "$here/probe/blink/blink_trial.lua" "$d/vscripts/bots/"
        fi
        printf '\n' >> "$d/vscripts/game/gameinit.lua"
        cat "$here/probe/blink_setup.lua" >> "$d/vscripts/game/gameinit.lua"
    else
        cp "$here/probe/native/ability_item_usage_generic.lua" "$d/vscripts/bots/"
    fi
else
    cp -a src/oha-cb814c6/bots "$d/vscripts/"
    cp -a src/oha-cb814c6/game/. "$d/vscripts/game/"
    if [[ $lineup == shadow ]]; then
        cp "$here/probe/shadow.lua" "$d/vscripts/bots/mind_shadow.lua"
        # Pin the offline comparison before either team has seen the first tick.
        (
            cd "$here/probe"
            date -u
            echo "${d##*/} last tick 0"
            sha256sum shadow_holdout.py
            cat shadow_holdout.py
        ) > "$d/holdout-plan.txt"
    fi
fi
echo "$lineup" > "$d/lineup"
echo "$scale" > "$d/timescale"
echo "$profile" > "$d/profile"
if [[ $mode == full || $isolated == yes ]]; then
    awk '$1=="\"buildid\"" {gsub(/\"/,"",$2);print $2;exit}' game/steamapps/appmanifest_570.acf >"$d/build-id"
    grep -Eq '^[0-9]+$' "$d/build-id" || { echo "Missing Steam build ID." >&2; exit 1; }
fi
cpu_limit=4
if [[ $lineup == axe || $lineup == axe_drill ]]; then
    cp "$here"/../../bots/axe/*.lua "$d/vscripts/bots/"
    mkdir "$d/vscripts/bots/tasks"
    cp "$here"/../../bots/tasks/*.lua "$d/vscripts/bots/tasks/"
    printf 'return "%s"\n' "${d##*/}" > "$d/vscripts/bots/axe_run.lua"
    "$compiler" --edition=2021 -O "$here/../../crates/axe/src/main.rs" -o "$d/axe"
    cpu_limit=$("$d/axe" --auto-threads)
    if [[ ${threads:-auto} != auto && $threads -gt $cpu_limit ]]; then
        echo "Requested $threads threads, but only $cpu_limit available." >&2
        exit 2
    fi
    echo "${threads:-auto}" > "$d/threads-requested"
    echo "$cpu_limit" > "$d/cpu-limit"
    drill=false
    if [[ $lineup == axe_drill ]]; then drill=true; fi
    route_field=
    if [[ -n $lane_test ]]; then
        route_field=", laneTest=\"$lane_test\""
        echo "$lane_test" > "$d/lane-test"
        cat "$here/probe/lane_score.lua" >> "$d/vscripts/bots/events.lua"
    fi
    if [[ -n $route ]]; then route_field=", route=\"$route\""; fi
    echo "return {wave=$wave, guard=$guard, growth=$growth, drill=$drill$route_field}" > "$d/vscripts/bots/axe_options.lua"
    if [[ $growth == true ]]; then
        python3 -B "$here/../metadata/axe_shop.py" game "$d" --growth
    elif [[ $lineup == axe ]]; then
        python3 -B "$here/../metadata/axe_shop.py" game "$d"
    fi
fi
echo "Requested timescale: ${scale}x"
cp login/linux64/steamclient.so "$d/home/.steam/sdk64/"
if [[ $isolated == no ]]; then
    "$compiler" --edition=2021 -O "$here/probe/echo.rs" -o "$d/echo"
fi
if [[ $lineup == decision || $lineup == duo || $lineup == tactics || $observe == yes || $lineup == team || $lineup == shadow ]]; then
    src=$lineup
    if [[ $lineup == tactics || $observe == yes || $lineup == shadow ]]; then src=duo; fi
    "$compiler" --edition=2021 -O "$here/probe/$src.rs" -o "$d/$lineup"
    if [[ $lineup == tactics || $observe == yes || $lineup == shadow ]]; then
        if [[ $(<"$d/build-id") != "$("$d/$lineup" --build)" ]]; then
            echo "Recalibrate for this Dota build." >&2
            exit 1
        fi
        snapshot=$("$d/$lineup" --snapshot)
        archive="$base/metadata/$snapshot"
        if [[ ! -d $archive ]]; then
            # Paired launches may both need the first extraction.
            ( flock -x 8
              if [[ ! -d $archive ]]; then
                  python3 -B "$here/../metadata/snapshot.py" game metadata
              fi
            ) 8>"$base/metadata.lock"
        fi
        [[ -d $archive ]] || { echo "Missing calibrated snapshot $snapshot" >&2; exit 1; }
        python3 -B "$here/../metadata/verify.py" "$archive" --game game
        cp "$archive/numbers.tsv" "$d/numbers.tsv"
        if [[ $lineup == tactics ]]; then "$d/tactics" --facts > "$d/vscripts/bots/facts.lua"; fi
        echo "snapshot=$snapshot"
    fi
fi
# shellcheck disable=SC2016
"${runner[@]}" run --pull=never --rm --name "d2m-${d##*/}" --network none --init \
    --cpus "$cpu_limit" --memory=6g --pids-limit 512 --ulimit core=0 --cap-drop ALL --security-opt=no-new-privileges \
    -v "$base/game/game:/dota/game:ro" -v "$d:/case" -v "$d/vscripts:/dota/game/dota/scripts/vscripts:ro" \
    -v "$here/probe:/probe:ro" -e "LINEUP=$lineup" -e "SCALE=$scale" -e "MODE=$mode" -e "PROFILE=$profile" \
    -e "EXPERIMENT=$experiment" -e "OBSERVE=$observe" -e "ARM=$arm" -e "ISOLATED=$isolated" -e "MATCH_ID=${d##*/}" \
    -e HOME=/case/home -e LD_LIBRARY_PATH=/dota/game/bin/linuxsteamrt64:/dota/game/dota/bin/linuxsteamrt64 \
    -e ENABLE_PATHMATCH=1 -w /dota/game "dota2mind-local:jammy-$EUID" bash -c '
        if [[ $LINEUP == axe || $LINEUP == axe_drill ]]; then
            for f in /case/vscripts/bots/tasks/*.lua; do luac5.2 -p "$f" || exit 1; done
            available=$(/case/axe --auto-threads) || exit 1
            requested=$(cat /case/threads-requested) || exit 1
            limit=$(cat /case/cpu-limit) || exit 1
            if (( available > limit )); then available=$limit; fi
            count=$requested
            if [[ $count == auto ]]; then count=$available; fi
            if (( count > available )); then
                echo "Requested $count threads, but only $available available in container." >&2
                exit 2
            fi
            echo "$count" > /case/threads
            echo "Axe CPU limit=$limit requested=$requested threads=$count"
        fi
        if [[ $ISOLATED == yes ]]; then
            for f in /case/vscripts/bots/*.lua; do luac5.2 -p "$f" || exit 1; done
            if [[ $LINEUP == blink || $LINEUP == decision ]]; then luac5.2 -p /probe/blink_setup.lua || exit 1; fi
            if [[ $LINEUP == axe_drill || $LINEUP == duo || $LINEUP == tactics || $OBSERVE == yes ]]; then luac5.2 -p /case/vscripts/game/gameinit.lua || exit 1; fi
            if [[ $LINEUP == axe_drill ]]; then
                /case/axe "$MATCH_ID" --live "$(cat /case/threads)" >/case/axe.log 2>&1 &
            elif [[ $OBSERVE == yes ]]; then
                "/case/$LINEUP" "$MATCH_ID" "--$LINEUP-live" >"/case/$LINEUP.log" 2>&1 &
            elif [[ $LINEUP == tactics ]]; then
                /case/tactics "$MATCH_ID" --tactics "$(cat /case/build-id)" "$ARM" "$EXPERIMENT" >/case/tactics.log 2>&1 &
            elif [[ $LINEUP == team || $LINEUP == duo ]]; then
                "/case/$LINEUP" "$MATCH_ID" >"/case/$LINEUP.log" 2>&1 &
            elif [[ $LINEUP == decision ]]; then
                (
                    /case/decision "$MATCH_ID"
                    if [[ $? == 75 ]]; then
                        sleep 0.4
                        exec /case/decision "$MATCH_ID"
                    fi
                ) >/case/decision.log 2>&1 &
            fi
        else
            lua5.2 /probe/stage.lua "$LINEUP" "$MODE" "$PROFILE" || exit 1
            /case/echo >/case/echo.log 2>&1 &
            if [[ $LINEUP == axe ]]; then
                for f in /case/vscripts/bots/*axe*.lua; do luac5.2 -p "$f" || exit 1; done
                /case/axe "$MATCH_ID" --live "$(cat /case/threads)" >/case/axe.log 2>&1 &
            elif [[ $LINEUP == shadow ]]; then
                luac5.2 -p /case/vscripts/bots/mind_shadow.lua || exit 1
                /case/shadow --shadow-live >/case/shadow.log 2>&1 &
            fi
        fi
        limit=135
        if [[ $LINEUP == team ]]; then limit=490; fi
        extra=()
        if [[ $MODE == full ]]; then
            limit=3600
            if [[ -f /case/lane-test ]]; then limit=900; fi
            extra=(+sv_logecho 1 +sv_logfile 0 +log on)
        fi
        date +%s.%N > /case/start
        timeout -k 8s "$limit" stdbuf -oL -eL ./bin/linuxsteamrt64/dota2 \
            -dedicated -insecure -nogc -nowatchdog -console -fill_with_bots \
            +sv_lan 1 +sv_hibernate_when_empty 0 +dota_start_ai_game 1 \
            +dota_surrender_on_disconnect 0 +dota_auto_surrender_all_disconnected_timeout 86400 \
            +sv_cheats 1 +host_timescale "$SCALE" +dota_force_gamemode 1 "${extra[@]}" +map dota >/case/stdout.log 2>&1 &
        pid=$!
        if [[ $ISOLATED == yes && $LINEUP != native ]]; then
            while kill -0 "$pid" 2>/dev/null; do
                sleep 1
                if [[ $LINEUP == team ]]; then
                    [[ $(grep -c "^MIND_TEAM_END " /case/stdout.log) -ge 10 ]] || continue
                elif ! grep -q "^MIND_${LINEUP^^}_END " /case/stdout.log; then
                    continue
                fi
                kill -TERM "$pid" 2>/dev/null || :
                break
            done
        elif [[ $MODE == full ]]; then
            while kill -0 "$pid" 2>/dev/null; do
                sleep 2
                ps -C dota2 -o rss=,cputimes= >>/case/resources || :
                if [[ -f /case/lane-test ]] && grep -q "^MIND_LANE 900 " /case/stdout.log; then
                    kill -TERM "$pid" 2>/dev/null || :
                    break
                fi
                if grep -q "^S:Gamerules: entering state .*DOTA_GAMERULES_STATE_POST_GAME" /case/stdout.log; then
                    sleep 2
                    kill -TERM "$pid" 2>/dev/null || :
                    break
                fi
            done
        fi
        wait "$pid"
        rc=$?
        date +%s.%N >/case/end
        echo "$rc" > /case/exit-code
        if [[ $MODE == full ]]; then exit 0; fi
        if [[ $ISOLATED == yes && $LINEUP != native && $rc == 143 ]]; then exit 0; fi
        if [[ $rc != 124 ]]; then exit "$rc"; fi'
if [[ -n $lane_test ]]; then
    python3 -IB "$here/probe/axe_lane.py" "$d" | tee "$d/lane.json"
    exit 0
fi
if [[ $mode == full ]]; then
    python3 -IB "$here/probe/match.py" "$d"
    if [[ $lineup == axe ]]; then
        python3 -IB "$here/probe/axe_report.py" "$d/axe" "$d" --save
    elif [[ $lineup == shadow ]]; then
        python3 -IB "$here/probe/shadow_report.py" "$d/shadow" "$d" --save
    fi
    exit 0
fi
if [[ $isolated == yes ]]; then
    if [[ $growth == true ]]; then
        python3 -IB "$here/probe/axe_drill_report.py" --growth "$d/stdout.log" | tee "$d/summary.txt"
    elif [[ $observe == yes ]]; then
        python3 -IB "$here/probe/${lineup}_report.py" "$d/$lineup" "$d" | tee "$d/summary.txt"
    elif [[ $experiment == adaptive ]]; then
        python3 -IB "$here/probe/motion.py" --adaptive check "$d/tactics" "$d" | tee "$d/summary.txt"
    elif [[ $motion == true ]]; then
        python3 -IB "$here/probe/motion.py" check "$d/tactics" "$d" | tee "$d/summary.txt"
    elif [[ -n $arm ]]; then
        python3 -IB "$here/probe/compare.py" check "$d/tactics" "$d" | tee "$d/summary.txt"
    elif [[ $lineup == tactics ]]; then
        python3 -IB "$here/probe/tactics_report.py" "$d/tactics" "$d" | tee "$d/summary.txt"
    else
        python3 -I "$here/probe/${lineup}_report.py" "$d/stdout.log" | tee "$d/summary.txt"
    fi
else
    awk -v lineup="$lineup" -f "$here/probe/verify.awk" "$d/stdout.log" | tee "$d/summary.txt"
fi
