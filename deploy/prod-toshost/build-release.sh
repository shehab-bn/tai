#!/bin/sh
# Release-builder only. Fetch dependencies on an authorized build host.
set -eu
[ "$#" -eq 1 ] || { echo "Usage: $0 ABSOLUTE_OUTPUT_DIRECTORY" >&2; exit 2; }
case "$1" in /*) destination=$1;; *) exit 2;; esac
: "${TOSAI_PYTHON_IMAGE:?Supply a pinned Python 3.13 Bookworm image}"
: "${TOSAI_UV_IMAGE:?Supply a pinned uv builder image}"
for image in "$TOSAI_PYTHON_IMAGE" "$TOSAI_UV_IMAGE"; do
    printf '%s\n' "$image" | grep -Eq '@sha256:[a-f0-9]{64}$' || exit 2
done
# Reject cross-builds before preparing files or fetching dependencies.
if [ "${TOSAI_BUILD_PLATFORM:-linux/amd64}" != linux/amd64 ] ||
   [ "$(uname -s):$(uname -m)" != Linux:x86_64 ] ||
   [ "$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')" != linux/amd64 ] ||
   ! docker buildx version >/dev/null; then
    echo "Build on native Linux amd64 with an amd64 Docker daemon and Docker Buildx." >&2
    exit 1
fi
git_root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
(cd "$git_root" && python3 scripts/check-release-paths.py --head)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
git -C "$git_root" archive HEAD | tar -x -C "$work"
mkdir -p "$destination"
[ ! -e "$destination/web" ] || { echo "Use a fresh release directory." >&2; exit 1; }
DOCKER_BUILDKIT=1 docker build --platform linux/amd64 --build-arg "PYTHON_IMAGE=$TOSAI_PYTHON_IMAGE" \
    --build-arg "UV_IMAGE=$TOSAI_UV_IMAGE" --iidfile "$destination/image-id" \
    -f "$work/deploy/prod-toshost/Dockerfile" "$work"
image_id=$(cat "$destination/image-id")
[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image_id")" = linux/amd64 ] ||
    { echo "Built image is not Linux amd64." >&2; exit 1; }
docker image save "$image_id" -o "$destination/api-image.tar"
cd "$work/web"
npm ci --no-audit --no-fund --update-notifier=false
NEXT_TELEMETRY_DISABLED=1 TOSAI_WEB_STATIC_EXPORT=1 npm run build
test -r out/index.html
mv out "$destination/web"
printf '%s\n' "$(git -C "$git_root" rev-parse HEAD)" >"$destination/revision"
mkdir -p "$destination/deploy"
cp -R "$work/deploy/prod-toshost" "$destination/deploy/"
cp "$destination/revision" "$destination/web/tosai-release.txt"
