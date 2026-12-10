#!/bin/sh
# Target operator only. This contacts the existing vhost over loopback.
set -eu
wait_api() {
    attempt=0
    while [ "$attempt" -le 60 ]; do
        if health=$(curl -q -fsS --noproxy '*' --max-time 2 http://127.0.0.1:8090/health) &&
            printf '%s\n' "$health" | grep -Fq '"ok":true'; then
            return 0
        fi
        attempt=$((attempt + 1))
        [ "$attempt" -gt 60 ] || sleep 1
    done
    echo "TosAI API did not become ready on port 8090." >&2
    return 1
}

if [ "${1:-}" = --wait-api ]; then
    wait_api
    exit
fi

# Existing origin reachability only. The TosAI checks below still verify TLS.
status=$(curl -q -ksS --max-time 10 --noproxy '*' --resolve toshost.com:443:127.0.0.1 \
    -o /dev/null -w '%{http_code}' https://toshost.com/)
[ "$status" = 200 ] || { echo "toshost.com returned $status; expected 200." >&2; exit 1; }
[ "${1:-}" != "--baseline" ] || exit 0
revision=$(cat /opt/tosai/current/revision)
served_revision=$(curl -q -fsS --max-time 10 --noproxy '*' --resolve tai.tos.llc:443:127.0.0.1 \
    https://tai.tos.llc/tosai-release.txt)
[ "$served_revision" = "$revision" ]
health=$(curl -q -fsS --max-time 10 --noproxy '*' --resolve tai.tos.llc:443:127.0.0.1 \
    https://tai.tos.llc/api/health)
printf '%s\n' "$health" | grep -Fq '"ok":true'
status=$(curl -q -sS --max-time 10 --noproxy '*' --resolve tai.tos.llc:443:127.0.0.1 \
    -o /dev/null -w '%{http_code}' https://tai.tos.llc/api/me)
[ "$status" = 401 ]
echo "TLS, exact TosAI release, API health, login boundary and existing vhost passed."
