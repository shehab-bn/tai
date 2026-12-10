#!/bin/sh
set -eu
: "${TOSAI_API_IMAGE:?Missing immutable API image ID}"
: "${FORWARDED_ALLOW_IPS:?Missing dedicated bridge gateway IP}"
printf '%s\n' "$TOSAI_API_IMAGE" | grep -Eq '^sha256:[a-f0-9]{64}$'
unset SSH_AUTH_SOCK
if grep -Eq '^[[:space:]]*SSH_AUTH_SOCK([[:space:]]|=|$)' /etc/tosai-prod/api.env; then
    echo "A Staff SSH setting is present in the Cloud environment file." >&2
    exit 1
fi
uid=$(id -u tosai)
gid=$(id -g tosai)
exec /usr/bin/docker run --rm --pull=never --name tosai-prod-api \
    --user "$uid:$gid" --read-only --tmpfs /tmp:rw,nosuid,nodev,noexec,size=32m \
    --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=128 --memory=768m --memory-swap=768m --cpus=1 \
    --network tosai-prod --publish 127.0.0.1:8090:8090 \
    --env-file /etc/tosai-prod/api.env --env TOSAI_MODE=cloud --env TOSAI_SECURE_COOKIE=1 \
    --env TOSAI_DATA_DIR=/state --env "FORWARDED_ALLOW_IPS=$FORWARDED_ALLOW_IPS" \
    --env TOSAI_CLOUD_GIT_IMPORT=0 --env TOSAI_CLIENT_SSH_ENABLED=0 --env TOSAI_SERVERS_JSON=/nonexistent/staff-registry \
    --env TOSAI_WORKSPACE_DOCKER_SOCKET= --env TOSAI_WORKSPACE_IMAGE= \
    --mount type=bind,source=/opt/tosai/state,target=/state "$TOSAI_API_IMAGE"
