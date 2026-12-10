#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
if [ -e .env ] || [ -L .env ] || [ -e data ] || [ -L data ]; then
    echo "Use a source copy with no .env or data directory." >&2
    exit 1
fi

scratch=$(mktemp -d "$PWD/.pytest-run.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
trap 'exit 1' HUP INT TERM

UV_PROJECT_ENVIRONMENT="$scratch/venv" uv --no-config sync --locked --offline --no-managed-python
mkdir "$scratch/home"
env -i PATH="$PATH" HOME="$scratch/home" LITELLM_LOCAL_MODEL_COST_MAP=True \
    TOSAI_TEST_WORKSPACE_DOCKER="${TOSAI_TEST_WORKSPACE_DOCKER:-}" \
    TOSAI_WORKSPACE_DOCKER_SOCKET="${TOSAI_WORKSPACE_DOCKER_SOCKET:-}" \
    TOSAI_WORKSPACE_IMAGE="${TOSAI_WORKSPACE_IMAGE:-}" \
    "$scratch/venv/bin/python" -I scripts/pytest-preflight.py "$@"
