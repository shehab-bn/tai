#!/bin/sh
# Run only on the surveyed target, through an authorized operating window.
set -eu
umask 077
[ "$#" -eq 2 ] && [ "$1" = --apply ] && [ "$(id -u)" -eq 0 ] ||
    { echo "Usage as root: $0 --apply RELEASE_DIRECTORY" >&2; exit 2; }
: "${TOSAI_BRIDGE_SUBNET:?Supply an unallocated dedicated private IPv4 subnet}"
release=$(cd "$2" && pwd -P)
kit=$release/deploy/prod-toshost
root=/opt/tosai
state=$root/state
config=/etc/tosai-prod
vhost=/etc/nginx/conf.d/tai.tos.llc.conf
unit=/etc/systemd/system/tosai-prod-api.service
image=$(cat "$release/image-id")
revision=$(cat "$release/revision")
printf '%s\n' "$image" | grep -Eq '^sha256:[a-f0-9]{64}$'
printf '%s\n' "$revision" | grep -Eq '^[a-f0-9]{40,64}$'
test -r "$release/web/index.html"
test -r "$release/web/tosai-release.txt"
test -r /etc/letsencrypt/live/tai.tos.llc/fullchain.pem
test -r /etc/letsencrypt/live/tai.tos.llc/privkey.pem
test -f "$config/api.env"
[ "$(stat -c '%a:%u' "$config/api.env")" = '600:0' ]
docker image inspect "$image" >/dev/null
awk '/^MemAvailable:/ { found=1; exit !($2 >= 944 * 1024) } END { if (!found) exit 1 }' /proc/meminfo
/bin/sh "$kit/smoke.sh" --baseline
exec 9>/run/lock/tosai-prod-install
flock -n 9
if ss -H -ltn 'sport = :8090' | grep -q . &&
   ! systemctl is-active --quiet tosai-prod-api.service; then
    echo "Port 8090 is already in use." >&2
    exit 1
fi
if ! getent passwd tosai >/dev/null; then
    useradd --system --user-group --no-create-home --home-dir "$root" --shell /usr/sbin/nologin tosai
fi
install -d -m 0755 "$root" "$root/releases"
install -d -o tosai -g tosai -m 0700 "$state"
install -d -m 0700 "$root/backups"
if ! docker network inspect tosai-prod >/dev/null 2>&1; then
    docker network create --driver bridge --subnet "$TOSAI_BRIDGE_SUBNET" tosai-prod >/dev/null
fi
[ "$(docker network inspect -f '{{.Driver}}' tosai-prod)" = bridge ]
[ "$(docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' tosai-prod)" = "$TOSAI_BRIDGE_SUBNET" ]
docker network inspect -f '{{range .Containers}}{{println .Name}}{{end}}' tosai-prod |
    awk 'NF && $0 != "tosai-prod-api" { bad=1 } END { exit bad }'
gateway=$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' tosai-prod)
printf '%s\n' "$gateway" | grep -Eq '^[0-9]+(\.[0-9]+){3}$'
target=$root/releases/$revision
if [ ! -d "$target" ]; then
    staged=$(mktemp -d "$root/releases/stage.XXXXXX")
    cp -R "$release/web" "$release/deploy" "$release/revision" "$staged/"
    chown -R root:root "$staged"
    chmod -R a+rX,go-w "$staged"
    chmod 0755 "$staged"
    mv "$staged" "$target"
fi
backup=$(mktemp -d "$root/backups/$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")
tar -czf "$backup/conf.d.tgz" -C /etc/nginx conf.d
for path in "$vhost" "$unit" "$config/container.conf"; do
    if [ -f "$path" ]; then
        cp -p "$path" "$backup/$(basename "$path")"
    fi
done
readlink "$root/current" >"$backup/previous" || :
systemctl is-enabled tosai-prod-api.service >"$backup/unit-enabled" 2>/dev/null || :
systemctl is-active tosai-prod-api.service >"$backup/unit-active" 2>/dev/null || :
rollback() { /bin/sh "$kit/rollback.sh" --restore "$backup"; }
trap 'rollback' EXIT
printf 'TOSAI_API_IMAGE=%s\nFORWARDED_ALLOW_IPS=%s\n' "$image" "$gateway" >"$backup/new-container.conf"
install -m 0600 "$backup/new-container.conf" "$config/container.conf"
install -m 0644 "$kit/tosai-prod-api.service" "$unit"
install -m 0644 "$kit/nginx.conf.example" "$vhost"
nginx -t
next=$root/current.next.$$
ln -s "$target" "$next"
mv -Tf "$next" "$root/current"
systemctl daemon-reload
systemctl enable tosai-prod-api.service
systemctl restart tosai-prod-api.service
/bin/sh "$kit/smoke.sh" --wait-api
systemctl reload nginx
/bin/sh "$kit/smoke.sh"
trap - EXIT
printf 'TosAI release %s activated. Rollback snapshot: %s\n' "$revision" "$backup"
