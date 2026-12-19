#!/usr/bin/env bash
# Standalone loopback test. Requires the prepared runtime and a local rustc.
set -euo pipefail
umask 077
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
root=${DOTA2_HOME:-"$HOME/.local/share/dota2mind"}
compiler=${RUSTC:-rustc}
if [[ -z ${RUSTC:-} && -x $root/runtime/rust/bin/rustc ]]; then
    compiler="$root/runtime/rust/bin/rustc"
fi
docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then docker_cmd=(sudo -n docker); fi
dir=$(mktemp -d "$root/runtime/probe.XXXXXXXX")
trap 'rm -f "$dir/echo"; rmdir "$dir"' EXIT
"$compiler" --edition=2021 -O "$here/probe/echo.rs" -o "$dir/echo"
# The inner shell owns the server PID.
# shellcheck disable=SC2016
"${docker_cmd[@]}" run --pull=never --rm --network none --cap-drop ALL \
    --security-opt=no-new-privileges --cpus=1 --memory=256m --pids-limit=32 \
    -v "$dir:/probe:ro" -v "$here/probe:/src:ro" "dota2mind-local:jammy-$EUID" \
    bash -ec '
        /probe/echo &
        pid=$!
        for i in {1..50}; do
            if (echo > /dev/tcp/127.0.0.1/4101) 2>/dev/null; then break; fi
            sleep 0.05
        done
        kill -0 "$pid"
        timeout 30 lua5.2 /src/client.lua
    '
