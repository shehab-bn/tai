#!/bin/sh
# Run on the target console after starting both units. Local loopback only.
set -eu
probe() {
    curl --noproxy '*' --proto '=http' --max-time 1 -fsS "$1"
}
ready() {
    health="$(probe http://127.0.0.1:8090/health 2>/dev/null)" &&
        printf '%s\n' "$health" | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin) != {"ok": True})' 2>/dev/null &&
        probe http://127.0.0.1:3090/ >/dev/null 2>&1
}

attempt=1
until ready; do
    if [ "$attempt" -ge 6 ]; then
        echo 'Loopback API or dashboard did not become ready.' >&2
        exit 1
    fi
    attempt=$((attempt + 1))
    sleep 1
done
echo 'Loopback API liveness and dashboard HTTP checks passed.'
