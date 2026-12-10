#!/bin/sh
# Run as an unprivileged release builder in a fresh checkout.
set -eu
cd "$(dirname "$0")/../.."
[ "$(id -u)" -ne 0 ] || { echo 'Use an unprivileged release builder.' >&2; exit 1; }
[ ! -e .env ] && [ ! -L .env ] && [ ! -e data ] && [ ! -L data ] ||
    { echo 'Use a fresh checkout without local configuration or state.' >&2; exit 1; }
uv sync --locked --no-dev
cd web
npm ci --no-audit --no-fund --update-notifier=false
NEXT_TELEMETRY_DISABLED=1 TOSAI_API_URL=http://127.0.0.1:8090 npm run build
