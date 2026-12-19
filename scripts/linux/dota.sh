#!/usr/bin/env bash
# Dota 2 preflight and private SteamCMD installation (Linux x86_64).
set -euo pipefail
umask 077
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd "$here/../.." && pwd -P)
root=${DOTA2_HOME:-"$HOME/.local/share/dota2mind"}
image="dota2mind-local:jammy-$(id -u)"
archive_url=https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz

fail() { echo "$*" >&2; exit 1; }
case ${1:-} in
    prepare|install|check) action=$1 ;;
    *) fail "Usage: DOTA2_HOME=/absolute/data/path bash $0 prepare|install|check" ;;
esac
[[ $(uname -sm) == "Linux x86_64" && $EUID != 0 ]] || fail "Run as a normal user on x86_64 Linux."
[[ $root == /* && $root != / && $root != *:* ]] || fail "Choose an absolute DOTA2_HOME outside the repository."
root=$(realpath -m "$root")
[[ "$root/" != "$repo/"* && $root != / ]] || fail "Keep Steam data outside Git."
docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then docker_cmd=(sudo -n docker); fi

check_game() {
    local path missing=0
    for path in game/bin/linuxsteamrt64/dota2 game/dota/gameinfo.gi game/dota/pak01_dir.vpk; do
        if [[ ! -s "$root/game/$path" ]]; then echo "Missing: $path"; missing=1; fi
    done
    if [[ ! -x "$root/game/game/bin/linuxsteamrt64/dota2" ]]; then missing=1; fi
    if ! compgen -G "$root/game/game/dota/pak01_[0-9]*.vpk" >/dev/null; then
        echo 'Missing: numbered content packs'; missing=1
    fi
    ((missing == 0)) || return 1
    echo "Game file preflight passed. Launch still requires a separate test."
}

if [[ $action == check ]]; then check_game; exit; fi
mkdir -p "$root"
[[ -O $root && $(stat -c %a "$root") == 700 ]] || fail "Use a private data directory owned by you (mode 700)."
mkdir -p "$root"/{game,login,runtime}
exec 9>"$root/steam-install.lock"
flock -n 9 || fail "Another SteamCMD operation is running."

if [[ $action == prepare ]]; then
    "${docker_cmd[@]}" build --build-arg "RUN_UID=$EUID" --build-arg "APT_MIRROR=${APT_MIRROR:-}" -t "$image" "$here"
    archive="$root/runtime/steamcmd_linux.tar.gz"
    curl --fail --location --proto '=https' --retry 3 "$archive_url" -o "$archive.part"
    tar -tzf "$archive.part" >/dev/null
    mv "$archive.part" "$archive"
fi
"${docker_cmd[@]}" image inspect "$image" >/dev/null || fail "Run prepare first."
if [[ ! -x "$root/login/steamcmd.sh" ]]; then
    tar -xzf "$root/runtime/steamcmd_linux.tar.gz" -C "$root/login"
fi
run=( "${docker_cmd[@]}" run --pull=never --rm --hostname dota2mind-steam
    --cpus=3 --memory=6g --pids-limit 512 --cap-drop=ALL --security-opt=no-new-privileges
    -v "$root/login:/home/dota" -v "$root/game:/dota" )
if [[ $action == prepare ]]; then
    "${run[@]}" "$image" ./steamcmd.sh +quit
    exit
fi
[[ -t 0 && -t 1 ]] || fail "Run install in your own interactive SSH terminal."
read -r -p 'Steam account name (not password): ' account
[[ $account =~ ^[a-zA-Z0-9_]+$ && $account != anonymous ]] || fail "Enter a Steam login name."
"${run[@]}" -it "$image" ./steamcmd.sh +@ShutdownOnFailedCommand 1 \
    +force_install_dir /dota +login "$account" +app_update 570 validate +quit
check_game
