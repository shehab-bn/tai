#!/bin/sh
set -eu
[ "$#" -eq 2 ] && [ "$1" = --restore ] && [ "$(id -u)" -eq 0 ] ||
    { echo "Usage as root: $0 --restore BACKUP_DIRECTORY" >&2; exit 2; }
backup=$(cd "$2" && pwd -P)
root=/opt/tosai
case "$backup" in "$root"/backups/*) ;; *) exit 2;; esac
test -r "$backup/conf.d.tgz"
test -r "$backup/previous"
systemctl stop tosai-prod-api.service || :
systemctl disable tosai-prod-api.service || :
for path in /etc/nginx/conf.d/tai.tos.llc.conf /etc/systemd/system/tosai-prod-api.service /etc/tosai-prod/container.conf; do
    copy=$backup/$(basename "$path")
    if [ -f "$copy" ]; then
        cp -p "$copy" "$path"
    else
        rm -f "$path"
    fi
done
previous=$(cat "$backup/previous")
if [ -n "$previous" ]; then
    case "$previous" in "$root"/releases/*) ;; *) exit 2;; esac
    test -d "$previous"
    next=$root/current.rollback.$$
    ln -s "$previous" "$next"
    mv -Tf "$next" "$root/current"
else
    rm -f "$root/current"
fi
systemctl daemon-reload
nginx -t
systemctl reload nginx
if grep -Fxq enabled "$backup/unit-enabled"; then systemctl enable tosai-prod-api.service; fi
kit=$(dirname "$0")
if grep -Fxq active "$backup/unit-active"; then
    systemctl start tosai-prod-api.service
    /bin/sh "$kit/smoke.sh" --wait-api
    /bin/sh "$kit/smoke.sh"
else
    /bin/sh "$kit/smoke.sh" --baseline
fi
